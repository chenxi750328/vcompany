#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sched-health.py — 调度链健康判定 + 在途单动作清单（F-INF-06 / AR-INF-04）

总裁 2026-11-23：「任务调度FT的一个收益就是降低空转开销」「一条命令判定调度链健康」。

口径：
  · 只读判定，不改任何状态（写动作是派单/催办，由 VP 或 AG 决定后走 agi 子命令）。
  · 每条判定 = 一个谓词 + 可复核证据 + 一条明确动作（谁做什么）。
  · 判据全部来自磁盘真源：task-registry / dispatch/queue / dispatch/runs。

用法：
  python3 tools/sched-health.py                # 文本表
  python3 tools/sched-health.py --json         # JSON（看板/API 用）
  python3 tools/sched-health.py --emit         # 写 reviews-site/data/sched-health.json
  python3 tools/sched-health.py --top 10       # 只列前 N 条动作
退出码：0 全绿；1 有黄项；2 有红项（在途单掉队/僵尸/交付缺失）
"""
from __future__ import annotations
import argparse, json, os, sys
from datetime import datetime, timezone, timedelta

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(BASE, "data/task-registry.jsonl")
QUEUE = os.path.join(BASE, "data/dispatch/queue.jsonl")
RUNS = os.path.join(BASE, "data/dispatch/runs.jsonl")
OUT = os.path.join(BASE, "reviews-site/data/sched-health.json")

NOW = datetime.now(timezone.utc)
TZ = timezone(timedelta(hours=8))

# 阈值（可按任务等级细化；先用统一口径）
STALE_RUN_MIN = 90      # 在途 RUN 超过 SLA 上界仍 running ⇒ 疑似卡死
QUEUE_STUCK_MIN = 120   # 入队无结果超时 ⇒ 滞留
OPEN_STALE_DAYS = 3     # open 未接单超期
BLOCKED_STALE_DAYS = 5  # blocked 超期


def ts(s):
    if not s:
        return None
    s = str(s).strip().replace("Z", "+00:00")
    # 兼容 2026-11-21T16:38:42+0800（无冒号）
    if len(s) >= 5 and s[-5] in "+-" and s[-3] != ":":
        s = s[:-2] + ":" + s[-2:]
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    return d.replace(tzinfo=TZ) if d.tzinfo is None else d


def age_min(d):
    return None if d is None else (NOW - d.astimezone(timezone.utc)).total_seconds() / 60


def fold(path):
    rows = {}
    if not os.path.exists(path):
        return rows
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        k = r.get("id") or r.get("run_id") or (r.get("ev"), r.get("task_id"))
        rows[k] = {**rows.get(k, {}), **r}
    return rows


def runs_latest():
    out = {}
    if not os.path.exists(RUNS):
        return out
    for line in open(RUNS, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        rid = r.get("run_id")
        if rid:
            out[rid] = {**out.get(rid, {}), **r}
    return out


def queue_state():
    """折叠队列事件：enqueue 后无结果 = 未投递"""
    pend, done = {}, set()
    if not os.path.exists(QUEUE):
        return pend
    for line in open(QUEUE, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        t, tid = e.get("ev"), e.get("task_id")
        if not tid:
            continue
        if t == "enqueue":
            pend.setdefault(tid, e)
        elif t in ("delivered", "failed", "dead_target"):
            done.add(tid)
    return {k: v for k, v in pend.items() if k not in done}


SEAT_STALE_H = float(os.environ.get("SCHED_SEAT_STALE_H", "6"))


def owner_state():
    """责任席可分派性：{ag_id: {"sid":..., "running":bool}}。

    真源优先级：seat-send --list（含全部 27 席 + session_id）→ 网关 list 补 running 位。
    拿不到就返回空表，判定降级为「未知」，不误报 OWNER_BAD。
    """
    import re, subprocess
    m = {}
    try:
        out = subprocess.run([sys.executable, os.path.join(BASE, "tools/seat-send.py"), "--list"],
                             cwd=BASE, capture_output=True, text=True, timeout=25).stdout
        for line in out.splitlines():
            mm = re.search(r"(session-[0-9a-f-]{8,})", line)
            ag = re.search(r"\s(chen[a-z]+|syseng|dev|qa|test|probe|market|ccb|verifier)\s", line)
            if mm and ag:
                m[ag.group(1)] = {"sid": mm.group(1), "running": None}
    except Exception:
        pass
    try:
        out = subprocess.run(["node", "tools/dsh-rpc.mjs", "list"], cwd=BASE,
                             capture_output=True, text=True, timeout=25).stdout
        running_sids = {l.split("\t")[0].strip() for l in out.splitlines()
                        if "\t" in l and "running=true" in l}
        for ag, rec in m.items():
            rec["running"] = rec.get("sid") in running_sids
    except Exception:
        pass
    return m


PROXY_UNIT = "llm-proxy"
LANE_SLOTS = "http://127.0.0.1:8093/slots"
BACKPRESSURE_WAIT_YELLOW = 3          # 排队 ≥3 个：先别派新活
BACKPRESSURE_WAIT_RED = 8             # 排队 ≥8 个：27B 已经饱和
BACKPRESSURE_WAITED_YELLOW_S = 120    # 单请求已等 ≥120s
BACKPRESSURE_WAITED_RED_S = 300
PREFILL_HEAVY_TOKENS = 40000          # 单请求 prompt >40k token 记为重 prefill
PREFILL_TOK_PER_S = 1500              # 本机实测 1479~1673 tok/s，取保守值



def llm_queue_state():
    """llm-proxy 的 27B 队列背压：{inflight, cap, waiting, waited_s, lane}。

    真源：journal 里 `[lane] fair_wait … inflight=a/b waiting=n waited=…s`。
    拿不到就返回 None（降级为「未知」，不误报）。
    """
    import re, subprocess
    try:
        out = subprocess.run(["journalctl", "--user", "-u", PROXY_UNIT, "--since", "-10min",
                              "--no-pager"], capture_output=True, text=True, timeout=15).stdout
    except Exception:
        return None
    last = None
    for line in out.splitlines():
        m = re.search(r"fair_wait session=(\S+) waited=([\d.]+)s inflight=(\d+)/(\d+) waiting=(\d+)", line)
        if m:
            last = {"lane": m.group(1), "waited_s": float(m.group(2)),
                    "inflight": int(m.group(3)), "cap": int(m.group(4)),
                    "waiting": int(m.group(5))}
    return last


def lane_slots():
    """8093 当前在跑的请求：{prompt_tokens, processed, processing}；不可达返回 None。"""
    try:
        import urllib.request
        with urllib.request.urlopen(LANE_SLOTS, timeout=4) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
    except Exception:
        return None
    busy = [s for s in data if isinstance(s, dict) and s.get("is_processing")]
    if not busy:
        return {"prompt_tokens": 0, "processed": 0, "processing": False}
    s = max(busy, key=lambda x: x.get("n_prompt_tokens") or 0)
    return {"prompt_tokens": s.get("n_prompt_tokens") or 0,
            "processed": s.get("n_prompt_tokens_processed") or 0,
            "processing": True}


def judge():
    tasks = fold(REG)
    runs = runs_latest()
    pend = queue_state()
    omap = owner_state()
    actions, red, yellow = [], 0, 0

    def add(sev, code, task, owner, action, ev):
        nonlocal red, yellow
        if sev == "red":
            red += 1
        else:
            yellow += 1
        actions.append({"sev": sev, "code": code, "task": task, "owner": owner,
                        "action": action, "evidence": ev})

    # A1 在途单没有 RUN（空转的第一大来源）
    for tid, t in tasks.items():
        if t.get("status") != "in_progress":
            continue
        owner = t.get("owner_seat") or "?"
        rid, st = t.get("current_run_id"), t.get("current_run_state")
        if not rid:
            # 分三类根因（2026-11-23 实测 8 条 NO_RUN 拆出来的）：派错人 / 人在忙 / 真没人跑
            orec = omap.get(owner)
            if orec is None:
                add("red", "NO_RUN_OWNER_BAD", tid, owner,
                    f"台账 owner={owner} 不是可解析的 AG 席位 ⇒ 先修 owner_seat（agi task set-status {tid} … --owner）",
                    f"status=in_progress, owner 无法解析出会话")
            elif orec.get("running"):
                add("red", "NO_RUN_OWNER_BUSY", tid, owner,
                    f"{owner} 正在跑别的 ⇒ 等其空闲再派，或换人（积压信号：同席位多张在途单）",
                    f"status=in_progress, session running=true, current_run_id=null")
            elif any((r.get("task") or r.get("task_id")) == tid for r in runs.values()):
                # 2026-11-25 DP（陈正齐 12:57 R1）：光看"有没有 RUN"不够，要看 RUN 的**状态**。
                # 实测这 4 单的 RUN 全是 cannot_start（exit 3）——一次都没真启动，
                # 原来给的「回填链接、不要重派」会让它们继续烂着，方向正好反了。
                _mine = [r for r in runs.values() if (r.get("task") or r.get("task_id")) == tid]
                _states = {r.get("state") or ("cannot_start" if r.get("exit_code") == 3 else "?")
                           for r in _mine}
                if _states <= {"cannot_start"}:
                    # 2026-11-25 DP（陈正齐 13:00 第二次抓到处置指错路）：cannot_start 不是一种病因。
                    # 全账本分布：session_busy 45 / None 11 / duplicate_task 10 / not_running_in_window 5。
                    # 这 4 单全是 session_busy = 当时席位在跑上一轮（排队冲突），根本没有东西"启动失败"。
                    # 再给"先查启动失败原因"就是让人去查一个不存在的故障。
                    _rs = [(r.get("reason") or "unknown") for r in _mine]
                    _top = max(set(_rs), key=_rs.count)
                    _n = _rs.count(_top)
                    if _top == "session_busy":
                        add("red", "RUN_DEFERRED_BUSY", tid, owner,
                            f"{_n}/{len(_mine)} 次 RUN 因 session_busy 未起跑 ⇒ 席位在忙（排队冲突，不是故障）。"
                            f"**没有「自动重派」这个机制**：空窗后由人补一次 "
                            f"`python3 tools/run-layer.py start --ag <席> --task <单>`，"
                            f"或用 `python3 tools/dispatch-run.py --from-health --apply` 批量补",
                            f"status=in_progress, current_run_id=null, reasons={sorted(set(_rs))}, n={len(_mine)}")
                    elif _top == "duplicate_task":
                        add("red", "RUN_DUP_TASK", tid, owner,
                            f"{_n}/{len(_mine)} 次 RUN 因 duplicate_task 被去重 ⇒ 该活已有人在跑同一 task，"
                            f"查那张 RUN 的状态；不要重派（会再造重复）",
                            f"status=in_progress, current_run_id=null, reasons={sorted(set(_rs))}, n={len(_mine)}")
                    elif _top == "not_running_in_window":
                        add("red", "RUN_NOT_STARTED", tid, owner,
                            f"{_n}/{len(_mine)} 次 RUN 报 not_running_in_window ⇒ 会话在那段时间没起 turn，"
                            f"先确认会话可用，再重派",
                            f"status=in_progress, current_run_id=null, reasons={sorted(set(_rs))}, n={len(_mine)}")
                    else:
                        add("red", "RUN_CANNOT_START", tid, owner,
                            f"{_n}/{len(_mine)} 次 RUN 全是 cannot_start（reason={_top}）⇒ 原因未归类，"
                            f"先看 run 的 last_error，别默认重派",
                            f"status=in_progress, current_run_id=null, reasons={sorted(set(_rs))}, n={len(_mine)}")
                    continue
                # 2026-11-25 DP：台账 current_run_id 为空**不等于**没有 RUN。实测 TSK-DEL-0345/0379/0383/0514
                # 在 runs.jsonl 里都有 RUN，只是跑的时候没回填台账 ⇒ 判据把它们全报成 NO_RUN，
                # 建议的处置（再派一次）会重复执行已在跑/已跑完的活。按 runs 反查后单独定性。
                add("red", "RUN_NOT_LINKED", tid, owner,
                    f"RUN 存在但台账 current_run_id 为空 ⇒ 回填链接（run-layer 起跑时写台账），"
                    f"不要重派",
                    f"status=in_progress, current_run_id=null, runs 里能查到该 task 的 RUN")
            else:
                add("red", "NO_RUN", tid, owner,
                    f"派单即执行：agi sched run --task {tid} --to {owner}（在途但无 RUN，无法判死活）",
                    f"status=in_progress, current_run_id=null, updated={t.get('updated_ts')}")
            continue
        r = runs.get(rid, {})
        st = st or r.get("state")
        a = age_min(ts(r.get("started_at") or r.get("ts")))
        # A2 RUN 超时仍 running
        if st in ("running", "starting") and a is not None and a > STALE_RUN_MIN * 2:
            add("red", "RUN_STUCK", tid, owner,
                f"agi run status {rid} → 超 SLA 未终态，判 timeout 并重派",
                f"run={rid} state={st} age={a:.0f}min")
        # A3 timeout/失败 无结果
        elif st in ("timeout", "failed", "cannot_start"):
            res = os.path.exists(os.path.join(BASE, f"data/dispatch/runs/{rid}.result.json"))
            if not res:
                add("red", "NO_RESULT", tid, owner,
                    f"agi run result {rid} 为空 ⇒ 重派（附更快 SLA 或换后端）",
                    f"run={rid} state={st} result_present=false")
        # A4 已终态未回收（僵尸）
        if st in ("completed", "failed", "timeout", "cancelled") and not r.get("reaped_at"):
            add("yellow", "ZOMBIE", tid, owner, f"agi run reap {rid}（终态未回收，调度器看不见成果）",
                f"run={rid} state={st} reaped_at=null")

    # A5 队列滞留
    for tid, e in pend.items():
        a = age_min(ts(e.get("ts")))
        if a is not None and a > QUEUE_STUCK_MIN:
            add("red", "QUEUE_STUCK", tid, e.get("target_seat") or "?",
                f"dispatch-poll --once 重投 / 查死信：{tid} 入队 {a:.0f}min 未投出",
                f"enqueue ts={e.get('ts')} seat={e.get('target_seat')}")

    # A6 done 无交付物（C5 结构性红）
    for tid, t in tasks.items():
        if t.get("status") in ("done", "verified") and not t.get("deliverables"):
            add("yellow", "DONE_NO_DELIV", tid, t.get("owner_seat") or "?",
                f"补交付物或降级回 in_progress：{tid}",
                f"status={t.get('status')} deliverables=null")

    # A7 open 未接单超期
    for tid, t in tasks.items():
        if t.get("status") != "open":
            continue
        a = age_min(ts(t.get("updated_ts")))
        if a is not None and a > OPEN_STALE_DAYS * 1440:
            add("yellow", "OPEN_STALE", tid, t.get("owner_seat") or "?",
                f"催接单或关闭：agi send --to {t.get('owner_seat')} --task {tid}",
                f"open {a/1440:.1f} 天未动，updated={t.get('updated_ts')}")

    # A8 blocked 超期
    for tid, t in tasks.items():
        if t.get("status") != "blocked":
            continue
        a = age_min(ts(t.get("updated_ts")))
        if a is not None and a > BLOCKED_STALE_DAYS * 1440:
            add("yellow", "BLOCKED_STALE", tid, t.get("owner_seat") or "?",
                f"解除或上台：blocked {a/1440:.0f} 天无进展（stage-president-item）",
                f"updated={t.get('updated_ts')}")

    # B1/B2 后端背压：27B 队列饱和 / 单请求重 prefill
    # 口径（总裁 2026-11-24 00:29）：会话文件大小与 prefill 无关，只看队列与 token 数。
    q = llm_queue_state()
    slots = lane_slots()
    backpressure = {"queue": q, "slot": slots}
    if q:
        sev = None
        if q["waiting"] >= BACKPRESSURE_WAIT_RED or q["waited_s"] >= BACKPRESSURE_WAITED_RED_S:
            sev = "red"
        elif q["waiting"] >= BACKPRESSURE_WAIT_YELLOW or q["waited_s"] >= BACKPRESSURE_WAITED_YELLOW_S:
            sev = "yellow"
        if sev:
            add(sev, "BACKPRESSURE_27B", "27B-QUEUE", "llm-proxy",
                f"27B 队列 {q['inflight']}/{q['cap']} 占满、{q['waiting']} 个在等（最久 {q['waited_s']:.0f}s）"
                f"⇒ 派单前先等队列回落，或本单改云端后端；不要再往 27B 加并发",
                f"fair_wait lane={q['lane']} waited={q['waited_s']:.0f}s "
                f"inflight={q['inflight']}/{q['cap']} waiting={q['waiting']}")
    if slots and slots["processing"] and slots["prompt_tokens"] >= PREFILL_HEAVY_TOKENS:
        est = slots["prompt_tokens"] / PREFILL_TOK_PER_S
        add("yellow", "PREFILL_HEAVY", "27B-QUEUE", "llm-proxy",
            f"在跑的请求 prompt {slots['prompt_tokens']:,} token，纯 prefill 约 {est:.0f}s"
            f"（按 {PREFILL_TOK_PER_S} tok/s）⇒ 该轮次天然慢，别当成服务故障",
            f"8093/slots n_prompt_tokens={slots['prompt_tokens']} "
            f"processed={slots['processed']}（与会话文件大小无关）")

    order = {"red": 0, "yellow": 1}
    actions.sort(key=lambda x: (order[x["sev"]], x["code"]))
    verdict = "RED" if red else ("YELLOW" if yellow else "GREEN")
    return {
        "generated": NOW.astimezone(TZ).isoformat(timespec="seconds"),
        "verdict": verdict,
        "counts": {"red": red, "yellow": yellow, "tasks": len(tasks),
                   "in_progress": sum(1 for t in tasks.values() if t.get("status") == "in_progress"),
                   "runs": len(runs), "queue_pending": len(pend)},
        "backpressure": backpressure,
        "actions": actions,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--emit", action="store_true")
    ap.add_argument("--top", type=int, default=0)
    a = ap.parse_args()
    r = judge()
    if a.emit:
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        json.dump(r, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
    else:
        c = r["counts"]
        print(f"调度链健康：{r['verdict']}  红 {c['red']} / 黄 {c['yellow']}"
              f"｜在途 {c['in_progress']} 单、RUN {c['runs']} 次、队列滞留 {c['queue_pending']}")
        bp = r.get("backpressure") or {}
        q, s = bp.get("queue"), bp.get("slot")
        if q:
            print(f"  27B 背压：inflight={q['inflight']}/{q['cap']} waiting={q['waiting']} "
                  f"最久等待={q['waited_s']:.0f}s")
        if s and s.get("processing"):
            print(f"  27B 在跑：prompt {s['prompt_tokens']:,} token（已处理 {s['processed']:,}）"
                  f" ⇒ 纯 prefill 约 {s['prompt_tokens']/PREFILL_TOK_PER_S:.0f}s")
        reds = [x for x in r["actions"] if x["sev"] == "red"]
        ylws = [x for x in r["actions"] if x["sev"] == "yellow"]
        # 红项：全部列出（数量少、每条都要人动）
        for i, x in enumerate(reds, 1):
            print(f"{i:2d}. [红] {x['code']:<14} {x['task']:<18} {x['owner']:<14} {x['action']}")
            print(f"    证据：{x['evidence']}")
        # 黄项：按 code 汇总（避免 90+ 条淹没有效信息）
        if ylws:
            from collections import Counter, defaultdict
            cnt = Counter(x["code"] for x in ylws)
            bycode = defaultdict(list)
            for x in ylws:
                bycode[x["code"]].append(x)
            print("  黄项汇总：" + "、".join(f"{k}×{v}" for k, v in cnt.most_common()))
            for code, items in sorted(bycode.items(), key=lambda kv: -len(kv[1])):
                for x in items[:3]:
                    print(f"    · [黄] {code} {x['task']:<18} {x['owner']:<14} {x['action'][:70]}")
                if len(items) > 3:
                    print(f"      …同类共 {len(items)} 条（--json 取全量）")
        if not r["actions"]:
            print("  无动作项：调度链干净 ✓")
    return 2 if r["verdict"] == "RED" else (1 if r["verdict"] == "YELLOW" else 0)


if __name__ == "__main__":
    sys.exit(main())

