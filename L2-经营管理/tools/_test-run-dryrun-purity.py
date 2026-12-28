#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-run-dryrun-purity.py — D-S0-1「dry-run 不 dry」回归。

背景（实测）：2026-11-24 11:30:43 为取 S0-1 证据跑
`run-layer.py start --ag 陈正齐 --task TSK-DEL-0442 --text … --dry-run`，
返回 rc=3/state=cannot_start/session_busy，**却在 RUN 表留下真行 run-20261124-113043-a581d7**。
读码后发现三处漏写保护（三处都会 append）：
  ① seat_unresolved 分支
  ② reject()（deliver_failed / duplicate_task / session_busy）
  ③ starting 行：先 append(starting)，再把内存 rec 改成 dry_run 而**不再落表**
     ⇒ 台账留一条永不收口的 starting 行（假 live run，30 分钟后被 monitor 当"卡住的 live"）

判据（每条都能红；`--red` 把 dry_run 保护拆掉，A1–A4 必须失败）：
  A1 dry-run + 会话空闲      ⇒ rc=0、append 调用 0 次、输出 dry_run=true/state=dry_run
  A2 dry-run + 会话忙        ⇒ rc=3、reason=session_busy、append 0 次
  A3 dry-run + 网关无此会话  ⇒ rc=3、reason=deliver_failed、append 0 次
  A4 dry-run + 席位解析失败  ⇒ rc=3、reason=seat_unresolved、append 0 次
  A5 对照：**真跑**（dry_run=False）在同条件下必须 append ≥1 次
     —— 防止把"不写"做成"整个 start 都不写了"这种假绿
  A6 文件级铁证：对真实 RUN 表做 sha256 前后比对，跑一次 CLI dry-run 后必须全等

用法：
  python3 tools/_test-run-dryrun-purity.py          # 全绿 rc=0
  python3 tools/_test-run-dryrun-purity.py --red    # 必须至少 A1/A2 变红，否则 rc=1
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("rl_dry", os.path.join(BASE, "tools", "run-layer.py"))
rl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rl)

RED = "--red" in sys.argv
RESULTS = []


class NS:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def run_one(*, seat, sessions_map, dry_run, argv_ag="陈正齐"):
    """在打桩环境里跑一次 cmd_start，返回 (rc, out_json, append_calls)。"""
    calls = []

    def fake_append(row):
        calls.append(dict(row))

    def fake_sessions():
        return sessions_map

    orig = (rl.resolve_seat, rl.sessions, rl.append, rl.reconcile, rl.is_running,
            rl.spawn_detached, rl.token_snapshot, rl.ledger_patch, rl.subprocess.run)
    rl.resolve_seat = lambda ag: seat
    rl.sessions = fake_sessions
    rl.append = fake_append
    rl.reconcile = lambda *a, **k: None
    rl.is_running = lambda sid: False
    rl.spawn_detached = lambda *a, **k: None
    rl.token_snapshot = lambda sid: 0
    rl.ledger_patch = lambda *a, **k: None

    class FakeProc:
        stdout = '{"accepted":true}'
        stderr = ""

    rl.subprocess.run = lambda *a, **k: FakeProc()

    a = NS(ag=argv_ag, task="TSK-FT-DRY", text="演练", sla=600, goal="", dry_run=dry_run)
    if RED:
        a.dry_run = False        # 拆掉保护：模拟"修复被回退"
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rc = rl.cmd_start(a)
    finally:
        (rl.resolve_seat, rl.sessions, rl.append, rl.reconcile, rl.is_running,
         rl.spawn_detached, rl.token_snapshot, rl.ledger_patch, rl.subprocess.run) = orig
    out = {}
    line = buf.getvalue().strip().splitlines()
    if line:
        try:
            out = json.loads(line[-1])
        except Exception:
            out = {"_raw": line[-1][:200]}
    return rc, out, calls


def chk(name, ok, detail):
    RESULTS.append((name, bool(ok), detail))
    print(("  ✅ " if ok else "  ❌ ") + name + "｜" + str(detail)[:200])


SEAT = {"clone_id": "chenzhengqi", "name": "陈正齐",
        "session": "session-10bc88c7-7481-4011-b55a-c552253742f8"}
IDLE = {SEAT["session"]: {"running": False}}
BUSY = {SEAT["session"]: {"running": True}}


def main():
    print("D-S0-1 dry-run 纯净性回归" + ("（RED 模式：保护被拆掉）" if RED else ""))
    print("① A1 dry-run + 会话空闲")

    rc, out, calls = run_one(seat=SEAT, sessions_map=IDLE, dry_run=True)
    chk("A1 dry-run 不写表", len(calls) == 0, "append 调用=%d（应 0）" % len(calls))
    chk("A1 rc=0（能受理）", rc == 0, "rc=%s" % rc)
    chk("A1 输出标 dry_run", out.get("dry_run") is True and out.get("state") == "dry_run",
        "state=%s dry_run=%s" % (out.get("state"), out.get("dry_run")))

    print("② A2 dry-run + 会话忙")
    rc, out, calls = run_one(seat=SEAT, sessions_map=BUSY, dry_run=True)
    chk("A2 不写表", len(calls) == 0, "append 调用=%d（应 0）" % len(calls))
    chk("A2 rc=3 + session_busy", rc == 3 and out.get("reason") == "session_busy",
        "rc=%s reason=%s" % (rc, out.get("reason")))

    print("③ A3 dry-run + 网关无此会话")
    rc, out, calls = run_one(seat=SEAT, sessions_map={}, dry_run=True)
    chk("A3 不写表", len(calls) == 0, "append 调用=%d（应 0）" % len(calls))
    chk("A3 rc=3 + deliver_failed", rc == 3 and out.get("reason") == "deliver_failed",
        "rc=%s reason=%s" % (rc, out.get("reason")))

    print("④ A4 dry-run + 席位解析失败")
    rc, out, calls = run_one(seat=None, sessions_map=IDLE, dry_run=True)
    chk("A4 不写表", len(calls) == 0, "append 调用=%d（应 0）" % len(calls))
    chk("A4 rc=3 + seat_unresolved", rc == 3 and out.get("reason") == "seat_unresolved",
        "rc=%s reason=%s" % (rc, out.get("reason")))

    print("⑤ A5 对照：真跑必须照写（否则「不写」就是假绿）")
    rc, out, calls = run_one(seat=SEAT, sessions_map=IDLE, dry_run=False)
    chk("A5 真跑 append≥1", len(calls) >= 1, "append 调用=%d（应 ≥1）" % len(calls))
    chk("A5 真跑首行是 starting", bool(calls) and calls[0].get("state") == "starting",
        "首行 state=%s" % (calls[0].get("state") if calls else None))
    chk("A5 真跑不标 dry_run", not any(c.get("dry_run") for c in calls), "含 dry_run 标记的行数=%d"
        % sum(1 for c in calls if c.get("dry_run")))

    print("⑥ A6 文件级铁证：真实 RUN 表 sha256 前后全等")
    ledger = os.path.join(BASE, "data", "dispatch", "runs.jsonl")

    def sha(p):
        h = hashlib.sha256()
        with open(p, "rb") as f:
            h.update(f.read())
        return h.hexdigest()

    before = sha(ledger)
    n_before = sum(1 for _ in open(ledger, encoding="utf-8"))
    p = subprocess.run([sys.executable, os.path.join(BASE, "tools", "run-layer.py"), "start",
                        "--ag", "陈正齐", "--task", "TSK-FT-DRY-A6", "--text", "演练", "--dry-run"],
                       cwd=BASE, capture_output=True, text=True)
    after = sha(ledger)
    n_after = sum(1 for _ in open(ledger, encoding="utf-8"))
    chk("A6 sha256 全等", before == after, "before=%s after=%s" % (before[:12], after[:12]))
    chk("A6 行数不变", n_before == n_after, "%d → %d" % (n_before, n_after))
    chk("A6 CLI 输出含 dry_run", '"dry_run": true' in (p.stdout or ""),
        "stdout=%s" % (p.stdout or p.stderr or "")[:160].replace("\n", " "))

    fails = [r for r in RESULTS if not r[1]]
    print("\n合计 %d 条断言，红 %d 条" % (len(RESULTS), len(fails)))
    if RED:
        # RED 模式：必须至少有一条红，否则说明这些断言永远不会红（假绿）
        if fails:
            print("RED 模式符合预期：拆掉保护后有 %d 条变红 ⇒ 断言真能红" % len(fails))
            return 0
        print("RED 模式失败：拆掉 dry-run 保护后断言仍全绿 ⇒ 这些断言没在守任何东西")
        return 1
    if fails:
        for f in fails:
            print("  红：%s｜%s" % (f[0], f[2]))
        return 1
    print("全绿")
    return 0


if __name__ == "__main__":
    sys.exit(main())
