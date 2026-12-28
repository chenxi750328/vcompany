#!/usr/bin/env python3
"""TSK-DEL-0474 可执行判据：pending-rulings.json 写路径（锁 / merge / 覆盖丢失 / 红判据）。

判据（对应 AC 2/3/4）：
  C1「不该丢却丢了」: 手写一张卡的 ruling → 触发一次生成器 → 该卡 ruling/status 必须仍在，且 write_audit 有 merges_n>=1
  C2「该报却静默」  : 外部持 .pending-rulings.lock → 生成器必须非零退出(LOCK_TIMEOUT)且目标文件 sha 与内容零变
  C3「能判红」      : 把生成器里的 flock 调用替换成 pass（桩）→ C2 的判据必须变红（即生成器照样写进去）

全程在临时目录跑，不碰生产文件。退出码 0=全绿，1=有红项。
用法: python3 tools/check-pending-rulings-lock.py [--json]
"""
import argparse
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

BASE = "/home/cx/dptest"
GEN = f"{BASE}/tools/auto-president-todo.py"
PROD = f"{BASE}/reviews-site/data/pending-rulings.json"


def full_sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def sha8(p):
    try:
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()[:8]
    except FileNotFoundError:
        return ""


def all_cards(d):
    out = []
    for k in ("president_items", "incomplete_items", "archived_items",
              "display_visible", "display_folded"):
        for c in (d.get(k) or []):
            if isinstance(c, dict) and c.get("id"):
                out.append(c)
    return out


def find_card(d, cid):
    return next((c for c in all_cards(d) if str(c.get("id")) == cid), None)


def hand_sign(target, cid):
    """手写一张已签核卡（模拟总裁已在 serve.py 签核落盘）。"""
    with open(target, encoding="utf-8") as f:
        d = json.load(f)
    c = find_card(d, cid)
    if c is None:
        raise SystemExit("找不到目标卡 %s" % cid)
    c["status"] = "ruled"
    c["status_text"] = "已裁决·A·president·HANDWRITTEN"
    c["ts"] = "2026-01-01T00:00:00+08:00"   # 让 refresh 的「台账更新」判据成立
    c["ruling"] = {"choice": "A", "by": "president", "at": "2026-11-24T00:00:00+08:00",
                   "status": "decided", "note": "TSK-DEL-0474 手写签核（判据用）"}
    with open(target, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
    return dict(c["ruling"])


def mk_env(tmp, timeout="5"):
    env = dict(os.environ)
    env.update({
        "AUTO_PENDING": os.path.join(tmp, "pending-rulings.json"),
        "AUTO_PENDING_LOCK": os.path.join(tmp, ".pending-rulings.lock"),
        "AUTO_WRITE_AUDIT": os.path.join(tmp, "write-audit.jsonl"),
        "AUTO_BACKUP_DIR": os.path.join(tmp, "backups"),
        "AUTO_QUEUE": os.path.join(tmp, "queue.jsonl"),
        "AUTO_ALERT_LOG": os.path.join(tmp, "alerts.jsonl"),
        "BOARD_FILTERED": os.path.join(tmp, "board-filtered.jsonl"),
        "AUTO_CLEANUP_HOLD": os.path.join(tmp, "no-such-hold-file"),
        "AUTO_LOCK_TIMEOUT": timeout,
    })
    open(env["AUTO_QUEUE"], "w").close()
    return env


def run_gen(gen_path, env, extra=None):
    p = subprocess.run([sys.executable, gen_path] + list(extra or []), env=env, cwd=BASE,
                       capture_output=True, text=True, timeout=300)
    return p


def last_audit(tmp):
    p = os.path.join(tmp, "write-audit.jsonl")
    if not os.path.exists(p):
        return None
    rows = [json.loads(x) for x in open(p, encoding="utf-8") if x.strip()]
    return rows[-1] if rows else None


def pick_card(d):
    for c in all_cards(d):
        if str(c.get("id", "")).startswith("TSK-"):
            return str(c["id"])
    return str(all_cards(d)[0]["id"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--fixture", default=os.environ.get("FIXTURE") or "",
                    help="判据输入固定件（不密封的老问题：直接读实时 pending-rulings.json，"
                         "卡面状态一变 C0 就不复现 ⇒ '可复算'不成立）。不给则对生产文件做一次性快照")
    ap.add_argument("--save-fixture", default="",
                    help="把本次快照落盘到该路径，便于他人/以后用 --fixture 复算（建议放 reports/evidence/<单号>/）")
    a = ap.parse_args()
    res = []

    # ---------- 输入密封（VP 01:4x 验收意见）：开始时把输入钉死成一份快照并记 sha ----------
    # 为什么必须钉死：C0/C1 原来读实时 pending-rulings.json，01:16 跑时 sha=fcfb1950，
    # 之后生成器/他人改动把卡面改了（sha=a2146f07），C0 就不再复现 —— 判据失去"可复算"。
    _src = a.fixture or PROD
    if not os.path.exists(_src):
        raise SystemExit("输入固定件不存在: %s" % _src)
    _snapdir = tempfile.mkdtemp(prefix="pb-fixture-")
    FIXTURE = os.path.join(_snapdir, "pending-rulings.json")
    shutil.copy2(_src, FIXTURE)
    _src_sha, _snap_sha = full_sha(_src), full_sha(FIXTURE)
    if _src_sha != _snap_sha:
        raise SystemExit("快照失败：sha 不一致 %s vs %s" % (_src_sha, _snap_sha))
    _gen_sha = full_sha(GEN)
    _pre_fix = os.environ.get("PRE_FIX_REF") or "72d5c1a7"
    _fixture_card = pick_card(json.load(open(FIXTURE, encoding="utf-8")))
    print("[fixture] source=%s" % _src)
    print("[fixture] sha256=%s（本次全部用例只用这份快照，不读实时文件）" % _src_sha)
    print("[fixture] card=%s pre_fix_ref=%s generator_sha256=%s" % (_fixture_card, _pre_fix, _gen_sha[:16]))
    if a.save_fixture:
        os.makedirs(os.path.dirname(a.save_fixture), exist_ok=True)
        shutil.copy2(FIXTURE, a.save_fixture)
        print("[fixture] 已落盘固定件: %s（复算：--fixture <该文件>）" % a.save_fixture)

    def check(name, ok, detail):
        res.append({"check": name, "ok": bool(ok), "detail": detail})
        print(("[PASS] " if ok else "[FAIL] ") + name + " :: " + detail)

    # ---------- C0/C1 不该丢却丢了：真实交错（生成器读到快照 → 总裁签核落盘 → 生成器写盘） ----------
    # 仪器化对照件（仅测试用，带 sleep 拉到读后写前）：旧版 = HEAD，新版 = 当前修复版。
    # 判据：C0 旧版必须「丢」（缺陷证据）；C1 新版必须「仍在」且 write_audit.merges_n>=1。
    def build_harness(tag, src_text, marker, inject):
        out = os.path.join(BASE, "tools", "_h-%s-auto-president-todo.py" % tag)
        open(out, "w", encoding="utf-8").write(src_text.replace(marker, inject + "\n" + marker, 1))
        return out

    # TSK-DEL-0474 回归修正：C0 必须钉在**修复前**那一版，不能用 HEAD —— 修复已进 main/分支后
    # HEAD 本身就是新版，C0 会假绿（实测 2026-11-24 01:2x：C0 报 "签核没丢"，因为它跑的就是修复版）。
    _pre_fix_ref = _pre_fix
    head_src = subprocess.run(["git", "show", _pre_fix_ref + ":tools/auto-president-todo.py"],
                              cwd=BASE, capture_output=True, text=True).stdout
    cur_src = open(GEN, encoding="utf-8").read()
    old_h = build_harness("old", head_src, '    with open(PENDING, "w") as f:',
                          "    import time as _t; _t.sleep(6); print('[harness] snapshot stale -> writing', flush=True)")
    new_h = build_harness("new", cur_src, '            _write_pending_locked(data)',
                          "            import time as _t; _t.sleep(6); print('[harness] writing under lock', flush=True)")

    def interleave(gen_path, tag):
        import threading
        tmp = tempfile.mkdtemp(prefix="pb-lock-%s-" % tag)
        target = os.path.join(tmp, "pending-rulings.json")
        shutil.copy2(FIXTURE, target)
        d = json.load(open(target, encoding="utf-8"))
        cid = pick_card(d)
        before = sha8(target)
        env = mk_env(tmp)
        pr = subprocess.Popen([sys.executable, gen_path], env=env, cwd=BASE,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        time.sleep(2.0)                     # 生成器已读完快照，正卡在 sleep 里
        ruling0 = hand_sign(target, cid)    # 模拟 serve.py 在锁内写入总裁签核
        signed_sha = sha8(target)
        out, _ = pr.communicate(timeout=300)
        after = sha8(target)
        dd = json.load(open(target, encoding="utf-8"))
        c = find_card(dd, cid) or {}
        aud = last_audit(tmp) or {}
        return {"rc": pr.returncode, "cid": cid, "ruling0": ruling0,
                "kept": (c.get("ruling") or {}) == ruling0, "status": c.get("status"),
                "before": before, "signed": signed_sha, "after": after,
                "merges_n": aud.get("merges_n"), "tmp": tmp, "out": (out or "")[-200:]}

    r0 = interleave(old_h, "c0")
    check("C0 旧版（修复前 72d5c1a7）在交错下丢签核=缺陷已复现",
          r0["rc"] == 0 and not r0["kept"],
          "card=%s ruling_kept=%s status=%r sha %s→签核%s→%s"
          % (r0["cid"], r0["kept"], r0["status"], r0["before"], r0["signed"], r0["after"]))
    r1 = interleave(new_h, "c1")
    check("C1 新版在交错下签核仍在且 merges_n>=1（不该丢却丢了）",
          r1["rc"] == 0 and r1["kept"] and r1["status"] == "ruled" and int(r1["merges_n"] or 0) >= 1,
          "card=%s ruling_kept=%s status=%r merges_n=%s sha %s→签核%s→%s"
          % (r1["cid"], r1["kept"], r1["status"], r1["merges_n"], r1["before"], r1["signed"], r1["after"]))
    for h in (old_h, new_h):
        try:
            os.unlink(h)
        except OSError:
            pass
    for r in (r0, r1):
        shutil.rmtree(r["tmp"], ignore_errors=True)

    # ---------- C2 该报却静默（外部持锁 → 必须超时报错且零写） ----------
    t2 = tempfile.mkdtemp(prefix="pb-lock-c2-")
    target2 = os.path.join(t2, "pending-rulings.json")
    shutil.copy2(FIXTURE, target2)
    env2 = mk_env(t2, timeout="0.5")
    lock_path = env2["AUTO_PENDING_LOCK"]
    before2 = sha8(target2)
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        p2 = run_gen(GEN, env2)
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
    after2 = sha8(target2)
    try:
        json.load(open(target2, encoding="utf-8"))
        parses = True
    except Exception:
        parses = False
    aud2 = last_audit(t2)
    check("C2 持锁超时→拒绝写盘且文件零变（该报却静默）",
          p2.returncode == 4 and before2 == after2 and parses and aud2 is None,
          "rc=%d sha %s→%s parses=%s audit_rows=%s timeout_msg=%s"
          % (p2.returncode, before2, after2, parses, "有" if aud2 else "无",
             "LOCK_TIMEOUT" in (p2.stdout or "")))

    # ---------- C3 红判据：删掉 flock 调用 → C2 判据必须变红 ----------
    src = open(GEN, encoding="utf-8").read()
    needle = "_fcntl.flock(fd, _fcntl.LOCK_EX | _fcntl.LOCK_NB)"
    stub_src = src.replace(needle, "pass  # 桩：故意删掉 flock 调用（TSK-DEL-0474 红判据）")
    t3 = tempfile.mkdtemp(prefix="pb-lock-c3-")
    stub = os.path.join(BASE, "tools", "_stub-nolock-auto-president-todo.py")
    open(stub, "w", encoding="utf-8").write(stub_src)
    target3 = os.path.join(t3, "pending-rulings.json")
    shutil.copy2(FIXTURE, target3)
    env3 = mk_env(t3, timeout="0.5")
    before3 = sha8(target3)
    fd3 = os.open(env3["AUTO_PENDING_LOCK"], os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd3, fcntl.LOCK_EX | fcntl.LOCK_NB)
        p3 = run_gen(stub, env3)
    finally:
        fcntl.flock(fd3, fcntl.LOCK_UN)
        os.close(fd3)
        try:
            os.unlink(stub)
        except OSError:
            pass
    after3 = sha8(target3)
    # 红判据成立 = 无锁桩照样写进去（rc=0 且 sha 变了）⇒ C2 的判据在缺锁时必然失败
    check("C3 判据能判红（删 flock 桩必须写进去）",
          p3.returncode == 0 and before3 != after3,
          "删锁桩 rc=%d sha %s→%s（写进去=判据会红；没写=判据无判别力）"
          % (p3.returncode, before3, after3))

    for d in (t2, t3):
        shutil.rmtree(d, ignore_errors=True)

    ok_all = all(r["ok"] for r in res)
    if a.json:
        print(json.dumps({"ok": ok_all, "checks": res}, ensure_ascii=False, indent=2))
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
