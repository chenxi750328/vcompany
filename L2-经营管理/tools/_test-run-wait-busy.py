#!/usr/bin/env python3
"""`run-layer start --wait-busy` 三阶自证（判据：忙是瞬时状态，不该让派单失败）。

一阶·正控：席先忙后闲（第 2 次查询起变空闲）⇒ 带 --wait-busy 派单成功（state≠cannot_start）
二阶·负控：席一直忙 ⇒ 必须 rc=3 且 reason=session_busy 且 busy_check=checked_busy_waited_expired
三阶·边界：--wait-busy=0（默认）⇒ 立刻拒，busy_check=checked_busy（旧行为不变，不许被新参数改掉）

做法：import run-layer，**只替换 `sessions_ex`**（网关读取），其余全走真代码路径；
`--dry-run` 保证零副作用（不 append、不投递、不碰会话）。
"""
from __future__ import annotations
import argparse, importlib.util, io, json, os, sys, contextlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

FIXTURE_TASK = "TSK-GRV-9001-FIXTURE"   # 台账外的假卡；配临时台账，绝不碰生产「卡上有 live run」这一层


def _isolate_ledger():
    """把台账钉到 /tmp 夹具：陈正齐 F2-7 实测——用真实生产卡号时，那张卡挂着复核自己的 RUN
    ⇒ 「该卡已有 live run」分支被触发 ⇒ 三阶全红（0/3）。夹具必须连台账一起隔离。"""
    import tempfile
    d = tempfile.mkdtemp(prefix="waitbusy-")
    reg = os.path.join(d, "registry.jsonl")
    with open(reg, "w", encoding="utf-8") as f:
        f.write(json.dumps({"id": FIXTURE_TASK, "task_id": FIXTURE_TASK, "status": "in_progress",
                            "category": "GRV", "owner_seat": "chenzhengqi",
                            "title": "繁忙等待夹具（台账外）", "ev": "create"}, ensure_ascii=False) + "\n")
    os.environ["TASK_REGISTRY"] = reg
    os.environ["TASK_REGISTER_ROOT"] = d
    return d


def load():
    sp = importlib.util.spec_from_file_location("rl", os.path.join(BASE, "tools/run-layer.py"))
    m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
    return m

def ns(**kw):
    d = dict(ag=None, task="", text="x", sla=600, dry_run=True, wait_busy=0, goal="", quiet=True)
    d.update(kw); return argparse.Namespace(**d)

def run_with_busy(m, sid, busy_seq, **kw):
    """busy_seq: 每次查询依次给出 running 值，用完后一直 False。只 patch sessions_ex。"""
    seq = list(busy_seq)
    def fake():
        running = seq.pop(0) if seq else False
        return True, {sid: {"running": running, "state": "running" if running else "idle"}}
    m.sessions_ex = fake
    buf, err = io.StringIO(), io.StringIO()
    rc = None
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            m.cmd_start(ns(**kw))
        rc = 0
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else 1
    out = buf.getvalue() + err.getvalue()
    return rc, out

def main():
    _isolate_ledger()
    m = load()
    sid = "session-deadbeef-0000-0000-0000-000000000001"
    # 让 sid 解析直接命中（cmd_start 走的是 resolve_seat()，不是 resolve_session）
    m.resolve_seat = lambda ag: {"clone_id": "fixture", "session": sid, "name": "测试席",
                                 "seat": "夹具席-FIXTURE", "ag_id": "fixture"}
    res = []

    # 一阶正控：忙 3 次后闲（wait_busy=60）⇒ 必须派出
    seq = [True] * 3
    rc, out = run_with_busy(m, sid, seq, ag="夹具席-FIXTURE", task=FIXTURE_TASK, wait_busy=60)
    ok1 = ("session_busy" not in out and "wait-busy" in out and '"state": "dry_run"' in out)
    res.append(dict(id="P1-BUSY-THEN-IDLE", ok=ok1, rc=rc,
                    got=("接受了等待并派出" if ok1 else out[-200:])))

    # 二阶负控：一直忙 ⇒ rc=3 session_busy 且 waited_expired
    rc, out = run_with_busy(m, sid, [True] * 10_000, ag="夹具席-FIXTURE", task=FIXTURE_TASK, wait_busy=1)
    # reject() 是 return 一个 JSON（不抛 SystemExit）⇒ 判据读**输出里的枚举**，不读进程 rc
    ok2 = ('"reason": "session_busy"' in out and '"exit_code": 3' in out
           and "checked_busy_waited_expired" in out and '"state": "cannot_start"' in out)
    res.append(dict(id="N1-BUSY-FOREVER", ok=ok2, rc=rc, got=out[-200:] if not ok2 else "rc=3 + waited_expired"))

    # 三阶边界：wait_busy=0 ⇒ 立刻拒，标记 checked_busy（旧行为）
    rc, out = run_with_busy(m, sid, [True] * 10, ag="夹具席-FIXTURE", task=FIXTURE_TASK, wait_busy=0)
    ok3 = ('"reason": "session_busy"' in out and '"exit_code": 3' in out
           and "checked_busy_waited_expired" not in out and '"busy_check": "checked_busy"' in out)
    res.append(dict(id="B1-NO-WAIT", ok=ok3, rc=rc, got=out[-200:] if not ok3 else "rc=3 + checked_busy（旧行为）"))

    bad = [r for r in res if not r["ok"]]
    print(json.dumps({"selftest": "run-wait-busy", "checks": res,
                      "summary": "%d 通过 / %d 失败" % (len(res) - len(bad), len(bad)),
                      "verdict": "PASS" if not bad else "FAIL"}, ensure_ascii=False, indent=1))
    return 0 if not bad else 1

if __name__ == "__main__":
    sys.exit(main())
