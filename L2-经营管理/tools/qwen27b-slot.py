#!/usr/bin/env python3
"""qwen27b-slot.py — QW27B 并发信号量（max 2）。

QW27B 是本地 Ollama 模型，KV cache 有限。并发 > 2 会导致 cache 互相驱逐，
任务变慢且浪费算力。本脚本提供 acquire/release/status 三个操作。

用法：
  python3 tools/qwen27b-slot.py acquire --ag <ag-id>   # 获取槽位（阻塞等待，超时 300s）
  python3 tools/qwen27b-slot.py release --ag <ag-id>   # 释放槽位
  python3 tools/qwen27b-slot.py status                  # 查看当前占用（含持有超 2h 告警）
  python3 tools/qwen27b-slot.py sweep                   # 扫描：≥2h 告警 / ≥4h 自动释放（timer 每小时跑）

退出码：0=成功, 1=超时/失败
"""
import argparse
import fcntl
import json
import os
import time
import pathlib
import sys

ROOT = "/home/cx/dptest"
SLOT_DIR = pathlib.Path(os.environ.get("QW27B_SLOT_DIR", "/home/cx/dptest/reports/qwen27b-slots"))
MAX_SLOTS = 2
TIMEOUT_SEC = 300  # 5 分钟超时

# ── 持有期护栏（2026-11-20 CTO 加，VP 批准参数）──────────────────────────────
# 起因：chenzhengfei 的槽位挂了 10h54m 没人 release，别人 acquire 会一直排队。
# 旧逻辑在 acquire 里 600s 就静默清掉持有者——那对正常长任务是误杀（COG 回归单条可跑十几分钟）。
# 新逻辑：≥WARN_AFTER 只告警不动手；≥FREE_AFTER 才自动释放并落台账（带原持有者/持有秒数/inflight）。
WARN_AFTER_SEC = 7200    # 2h  → WARN 到 reports/monitor/qwen27b-slot-alert.json
FREE_AFTER_SEC = 14400   # 4h  → 自动释放 + 台账
LEDGER = pathlib.Path("/home/cx/dptest/reports/change-ledger.jsonl")
ALERT = pathlib.Path("/home/cx/dptest/reports/monitor/qwen27b-slot-alert.json")

def ensure_dir():
    SLOT_DIR.mkdir(parents=True, exist_ok=True)

def _key(ag_id, session=None):
    """槽位标识：并发口径是「同时在跑的会话数」，不是「AG 数」。
    ⇒ 槽位键 = ag + session（同一 AG 开两个会话就要两个槽）。
    不传 session 时退化为按 AG（兼容老调用），但会打印提醒。"""
    if session:
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in session)
        return f"{ag_id}__{safe}"
    return ag_id


def _slot_file(ag_id, session=None):
    return SLOT_DIR / f"{_key(ag_id, session)}.slot"


def get_slots():
    """返回当前占用的槽位列表 [(ag_id, ts, session, key), ...]"""
    ensure_dir()
    slots = []
    for f in SLOT_DIR.glob("*.slot"):
        try:
            data = json.loads(f.read_text())
            slots.append((data.get("ag", f.stem), data.get("ts"), data.get("session"), f.stem))
        except Exception:
            slots.append((f.stem, "?", None, f.stem))
    return slots

def _inflight_now():
    """从 llm-proxy /api/status 读当前在途数（读不到就 None，不影响释放决策）。"""
    import urllib.request
    try:
        with urllib.request.urlopen("http://127.0.0.1:8310/api/status", timeout=3) as r:
            return (json.load(r).get("inflight") or {}).get("inflight")
    except Exception:
        return None

def _auto_release(f, data, held_sec, reason=""):
    """自动释放超期槽位：落台账 + 打印。不静默删。"""
    import datetime
    ag = data.get("ag", f.stem)
    row = {"ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
           "by": "qwen27b-slot.py", "kind": "slot-auto-release",
           "subject": f"QW27B 槽位自动释放 {ag}（持有 {int(held_sec)}s）",
           "ag": ag, "held_sec": int(held_sec), "reason": reason,
           "inflight_at_release": _inflight_now(),
           "rule": f"WARN>={WARN_AFTER_SEC}s / FREE>={FREE_AFTER_SEC}s（2026-11-20 VP 批准）"}
    try:
        with LEDGER.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:
        pass
    f.unlink(missing_ok=True)
    print(f"[qwen27b-slot] 自动释放超期槽位 {ag}（持有 {int(held_sec)}s > {FREE_AFTER_SEC}s）")

def _holder_sid(ag):
    """ag → sid。先 roster（席位名→会话），再 clones.json（分身→sid_current）。"""
    import os as _os
    try:
        d = json.load(open(_os.path.join(ROOT, "reports", "smartag-roster.json"), encoding="utf-8"))
        for a in d.get("agents") or []:
            if a.get("ag") == ag and a.get("session"):
                return a["session"]
    except Exception:
        pass
    try:
        d = json.load(open(_os.path.join(ROOT, "config", "agnet", "clones.json"), encoding="utf-8"))
        for c in d.get("clones") or []:
            if ag in (c.get("clone_id"), c.get("seat"), c.get("instance_of")) and c.get("sid_current"):
                return c["sid_current"]
    except Exception:
        pass
    return None


def _active_runs(ag):
    """该 ag 是否有活跃 run（running/queued/pending）。读不到 ⇒ 返回 None（未知）。"""
    import os as _os
    p = _os.path.join(ROOT, "data", "dispatch", "runs.jsonl")
    if not _os.path.exists(p):
        return None
    try:
        last = {}
        for line in open(p, encoding="utf-8"):
            try:
                o = json.loads(line)
            except Exception:
                continue
            last[o.get("run_id")] = o
        return sum(1 for o in last.values()
                   if str(o.get("ag") or o.get("seat") or "") == ag
                   and o.get("state") in ("running", "queued", "pending"))
    except Exception:
        return None


def _last_turn(sid):
    """该会话最后一轮的 (end_ts_ms, reason_kind, err_msg)；读不到返回 None。

    只在槽位已超 FREE_AFTER_SEC 时调用（罕见），不做全量扫描。
    """
    import glob as _g
    import subprocess as _sp
    if not sid:
        return None
    cands = _g.glob(os.path.expanduser("~/.dsh-02/sessions/*/%s/session.v4.jsonl.zstd" % sid))
    if not cands:
        return None
    try:
        raw = _sp.run(["zstd", "-dc", cands[0]], capture_output=True, timeout=300).stdout
    except Exception:
        return None
    last = None
    for line in raw.splitlines():
        if b'"turn/end"' not in line:
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        if o.get("type") == "turn/end":
            last = o
    if not last:
        return None
    d = last.get("data") or {}
    r = d.get("reason") or {}
    e = r.get("error")
    msg = (e.get("message") if isinstance(e, dict) else "") or ""
    return (last.get("time") or 0, r.get("kind"), msg[:120])


def _holder_dead(ag, held_sec, min_idle_sec):
    """持有者是否死亡（VP 2026-11-26 判據三条齐才可强拆）。

    返回 (dead, evidence)。三条：①无活跃 run ②超过 min_idle_sec 无产出 ③最后一轮 reason 是错误。
    任一条"未知"⇒ 不算死亡（保守：不可强拆）。
    """
    ev = {}
    sid = _holder_sid(ag)
    ev["sid"] = sid
    if not sid:
        # 读不到就会话本身（未注册 / 已归档 / 名字拼错）——与「有活跃 run」是两件事，
        # 分开写，否则现场看到的原因是错的（2026-11-26 CTO 负例实测踩到）。
        ev["why"] = "读不到持有者会话（未注册/已归档）⇒ 不可强拆（保守）"
        return False, ev
    nrun = _active_runs(ag)
    ev["active_runs"] = nrun
    if nrun is None or nrun > 0:
        ev["why"] = "有活跃 run 或 run 表不可读 ⇒ 不可强拆"
        return False, ev
    lt = _last_turn(sid)
    if lt is None:
        ev["why"] = "读不到最后一轮 ⇒ 不可强拆（保守）"
        return False, ev
    ts_ms, kind, msg = lt
    idle_sec = (time.time() * 1000 - ts_ms) / 1000 if ts_ms else None
    ev.update({"last_turn_kind": kind, "last_turn_err": msg,
               "idle_sec": int(idle_sec) if idle_sec else None})
    if idle_sec is None or idle_sec < min_idle_sec:
        ev["why"] = "无产出时长不足 %ds ⇒ 可能是正常长任务，不可强拆" % min_idle_sec
        return False, ev
    if kind != "error":
        ev["why"] = "最后一轮不是错误（%s）⇒ 属真泄漏/长任务，不强拆，仅告警" % kind
        return False, ev
    ev["why"] = "三条齐：无活跃 run + 静默 %ds + 最后一轮错误 ⇒ 持有者已死" % int(idle_sec)
    return True, ev


def sweep() -> int:
    """扫描所有槽位：≥2h 告警、≥4h 自动释放。供 systemd timer 每小时调用。"""
    import datetime
    slots = get_slots()
    now = time.time()
    warn, freed = [], []
    for f in SLOT_DIR.glob("*.slot"):
        try:
            data = json.loads(f.read_text())
            held = now - data.get("ts", 0)
        except Exception:
            continue
        ag = data.get("ag", f.stem)
        if held >= FREE_AFTER_SEC:
            # 2026-11-26 VP 判據：超时只是必要条件，不是充分条件 —— 正常长任务也会超 4h。
            # 必须先验「持有者是否死亡」（无活跃 run + 长静默 + 最后一轮是错误），三条齐才强拆。
            dead, ev = _holder_dead(ag, held, min_idle_sec=WARN_AFTER_SEC)
            if dead:
                _auto_release(f, data, held, reason="持有者死亡（%s）" % ev.get("why"))
                freed.append({"ag": ag, "held_sec": int(held), "evidence": ev})
                try:
                    import datetime as _dt
                    with open(os.path.join(ROOT, "reports", "qwen27b-slots-leaked.jsonl"), "a", encoding="utf-8") as fh:
                        fh.write(json.dumps({"ts": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                                             "ag": ag, "held_sec": int(held), "by": "sweep",
                                             "rule": "holder-death 三条齐", "evidence": ev},
                                            ensure_ascii=False) + "\n")
                except Exception:
                    pass
            else:
                warn.append({"ag": ag, "held_sec": int(held), "why": ev.get("why"), "evidence": ev})
        elif held >= WARN_AFTER_SEC:
            warn.append({"ag": ag, "held_sec": int(held)})
    ALERT.parent.mkdir(parents=True, exist_ok=True)
    ALERT.write_text(json.dumps({"ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                                 "warn": warn, "freed": freed,
                                 "thresholds": {"warn_sec": WARN_AFTER_SEC, "free_sec": FREE_AFTER_SEC}},
                                ensure_ascii=False), encoding="utf-8")
    print(f"QW27B 槽位扫描: 占用 {len(get_slots())}/{MAX_SLOTS}  WARN {len(warn)}  FREED {len(freed)}")
    for w in warn:
        print(f"  ⚠ {w['ag']} 已持有 {w['held_sec']}s（≥{WARN_AFTER_SEC}s）"
              + (f"｜未强拆：{w.get('why')}" if w.get("why") else ""))
    return 0

def acquire(ag_id: str, timeout: int = TIMEOUT_SEC, session: str = None) -> bool:
    """获取一个槽位。槽位键 = ag + session（并发口径是"同时在跑的会话数"）。

    ★ 查与写必须在**同一把文件锁**里：否则两个并发进程同时看到 1/2 会双双写入 ⇒ 3/2。
      2026-12-02 18:1x 现场真发生（两个 LangGraph 并发节点 + 一个未释放的旧槽）。
    """
    ensure_dir()
    deadline = time.time() + timeout
    if not session:
        print("[qwen27b-slot] 提示：未传 --session，按 AG 记一个槽；并发派单时应传会话 id",
              file=sys.stderr)

    lockf = SLOT_DIR / ".slot.lock"

    while time.time() < deadline:
        granted = False
        with open(lockf, "w") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            try:
                # 同一 (ag, session) 重复 acquire 幂等
                my_slot = _slot_file(ag_id, session)
                if my_slot.exists():
                    print(f"[qwen27b-slot] {ag_id}@{session or '-'} 已持有槽位，跳过")
                    return True

                # 清理真超期（>FREE_AFTER_SEC）的僵尸槽，留痕
                now = time.time()
                for f in list(SLOT_DIR.glob("*.slot")):
                    try:
                        data = json.loads(f.read_text())
                        held = now - data.get("ts", 0)
                        if held > FREE_AFTER_SEC:
                            _auto_release(f, data, held, reason="acquire 时发现超过 4h")
                    except Exception:
                        f.unlink()

                slots = get_slots()
                if len(slots) < MAX_SLOTS:
                    slot_file = _slot_file(ag_id, session)
                    payload = json.dumps({"ag": ag_id, "session": session, "ts": time.time()},
                                         ensure_ascii=False)
                    tmp = SLOT_DIR / (slot_file.name + ".tmp")
                    tmp.write_text(payload)
                    tmp.rename(slot_file)          # 原子落位
                    granted = True
                    print(f"[qwen27b-slot] {ag_id}@{session or '-'} 获取槽位"
                          f"（当前 {len(slots) + 1}/{MAX_SLOTS}）")
                else:
                    waiting = [f"{a}@{ss or '-'}" for a, _, ss, _ in slots]
                    print(f"[qwen27b-slot] {ag_id}@{session or '-'} 等待中（槽位满: {waiting}）",
                          end="\r")
            finally:
                fcntl.flock(lk, fcntl.LOCK_UN)
        if granted:
            return True
        time.sleep(2)

    print(f"\n[qwen27b-slot] {ag_id}@{session or '-'} 超时（{timeout}s），放弃")
    return False


def release(ag_id: str, session: str = None):
    """释放槽位。指定 session 只放那一个；不指定则放掉该 AG 名下全部槽位。"""
    ensure_dir()
    if session:
        slot_file = _slot_file(ag_id, session)
        if slot_file.exists():
            slot_file.unlink()
            print(f"[qwen27b-slot] {ag_id}@{session} 释放槽位")
        else:
            print(f"[qwen27b-slot] {ag_id}@{session} 无槽位可释放")
        return
    mine = [f for f in SLOT_DIR.glob("*.slot") if (json.loads(f.read_text()).get("ag")
            if f.stat().st_size else None) == ag_id]
    if not mine:
        print(f"[qwen27b-slot] {ag_id} 无槽位可释放")
        return
    for f in mine:
        f.unlink()
        print(f"[qwen27b-slot] {ag_id} 释放槽位（{f.stem}）")

def status():
    """显示当前槽位状态。"""
    slots = get_slots()
    print(f"QW27B 并发槽位: {len(slots)}/{MAX_SLOTS}")
    for ag, ts, session, key in slots:
        age = int(time.time() - ts) if ts != "?" else None
        if age is None:
            print(f"  - {ag} (?)")
            continue
        flag = "  ⚠ 超 2h" if age >= WARN_AFTER_SEC else ""
        print(f"  - {ag}@{session or '-'} ({age}s = {age/3600:.2f}h){flag}")
    if len(slots) < MAX_SLOTS:
        print(f"  - 空闲: {MAX_SLOTS - len(slots)}")

def main():
    parser = argparse.ArgumentParser(description="QW27B concurrency semaphore")
    parser.add_argument("action", choices=["acquire", "release", "status", "sweep"])
    parser.add_argument("--ag", required=False, help="AG id")
    parser.add_argument("--session", default=None,
                        help="会话 id：并发口径按会话计，同一 AG 的多个并发会话各占一槽")
    parser.add_argument("--timeout", type=int, default=TIMEOUT_SEC, help="acquire timeout (sec)")
    args = parser.parse_args()
    
    if args.action == "acquire":
        if not args.ag:
            print("ERROR: --ag required for acquire")
            sys.exit(1)
        ok = acquire(args.ag, args.timeout, args.session)
        sys.exit(0 if ok else 1)
    elif args.action == "release":
        if not args.ag:
            print("ERROR: --ag required for release")
            sys.exit(1)
        release(args.ag, args.session)
    elif args.action == "status":
        status()
    elif args.action == "sweep":
        sys.exit(sweep())

if __name__ == "__main__":
    main()
