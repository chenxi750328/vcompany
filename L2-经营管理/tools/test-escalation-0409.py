#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0409 判据测试：值勤升级链在格式门被拒后不得静默停发。

实证（2026-11-21 08:05:34）：小脑对 TSK-GRV-181839 发起升级 → stage-president-item 返回 rc=20
（E_RULING_SIX_SECTIONS_MISSING）→ 但调用方照样 mark_escalated=True → 08:06:46 日志
「wake hold: escalated」→ 该任务此后不再被催，总裁台零记录。

判据：
  T1 六段由升级链自填：note 含【问题】【背景】【描述】【根因】【措施】【决策建议】+【不裁会怎样】
  T2 选项三件套：每个选项含「选完会发生什么」+ 执行人
  T3 失败重试：前两次 rc=20、第三次 rc=0 ⇒ ok=True，attempts=3
  T4 全失败：ok=False，attempts=上限，且 reports/escalation-failed.jsonl 逐次留痕（字段齐）
  T5 门禁在调用方：_escalate 失败时 **不得** mark_escalated（成功后才可以）
  T6 闭环复位：close_wake(verdict=executed) 后 escalated=False（否则此后永不再唤醒）

用法：python3 tools/test-escalation-0409.py
"""
import importlib.util
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, (" | " + detail) if detail else ""))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class R:
    def __init__(self, rc, out=""):
        self.returncode = rc
        self.stdout = out
        self.stderr = ""


def main():
    cb = load("cerebellum", os.path.join(ROOT, "tools", "cerebellum.py"))
    wc = load("wake_core", os.path.join(ROOT, "tools", "wake_core.py"))
    cb.wake_core = wc

    row = {"id": "TSK-GRV-181839", "title": "值勤巡检任务", "owner_seat": "chenzhengfei"}

    # ---- T1 六段自填 ----
    title, note, options = cb.build_escalation_note("TSK-GRV-181839", row, None)
    need = ["【问题】", "【背景】", "【描述】", "【根因】", "【措施】", "【决策建议】"]
    miss = [s for s in need if s not in note]
    hard = [k for k in ("要您裁", "影响", "选项") if k not in note]
    check("T1 note 六段齐 + 五要素硬门槛（要您裁/影响/选项）", (not miss) and (not hard) and "不裁会怎样" in note,
          "缺六段=%s 缺硬要素=%s len=%d" % (miss, hard, len(note)))

    # ---- T2 选项三件套 ----
    opts = json.loads(options)
    bad = [o["label"] for o in opts if "选完会发生什么" not in o.get("detail", "") or "执行人" not in o.get("detail", "")]
    check("T2 每个选项含「选完会发生什么」+「执行人」", not bad, "不合格=%s" % bad)

    # ---- T3 重试后成功 ----
    os.environ["CER_ESCALATE_ATTEMPTS"] = "3"
    os.environ["CER_ESCALATE_SLEEP"] = "0"
    seq = [R(20, '{"problems":["E_RULING_SIX_SECTIONS_MISSING"]}'), R(20, '{"problems":["x"]}'), R(0, '{"id":"RUL-X"}')]
    calls = {"n": 0}

    def runner_ok(cmd):
        calls["n"] += 1
        return seq[min(calls["n"] - 1, len(seq) - 1)]

    ok, info = cb._escalate("TSK-GRV-181839", row, None, runner=runner_ok)
    check("T3 失败两次后成功 ⇒ ok=True 且 attempts=3", ok and info["attempts"] == 3,
          "ok=%s attempts=%s rc=%s" % (ok, info["attempts"], info["rc"]))

    # ---- T3b 命令行里真的带了六段 note（不是只存在于返回值）----
    sent = []
    cb._escalate("TSK-GRV-181839", row, None, runner=lambda c: (sent.append(c), R(0, "{}"))[1])
    cmd = sent[-1]
    note_arg = cmd[cmd.index("--note") + 1]
    check("T3b 实际传给 stage 的 --note 含六段", all(s in note_arg for s in need), "len=%d" % len(note_arg))

    # ---- T4 全失败 + 落盘 ----
    before = 0
    fp = cb._escalation_failed_path()
    if os.path.exists(fp):
        before = sum(1 for _ in open(fp, encoding="utf-8"))
    ok2, info2 = cb._escalate("TSK-GRV-181839", row, None, runner=lambda c: R(20, '{"problems":["E_RULING_SIX_SECTIONS_MISSING"]}'))
    after_lines = [json.loads(l) for l in open(fp, encoding="utf-8") if l.strip()] if os.path.exists(fp) else []
    added = after_lines[before:]
    fields_ok = all(all(k in r for k in ("ts", "task_id", "wake_id", "attempt", "rc", "problems")) for r in added)
    check("T4 全失败 ⇒ ok=False、attempts=3、逐次落盘且字段齐",
          (not ok2) and info2["attempts"] == 3 and len(added) == 3 and fields_ok,
          "ok=%s attempts=%s 新增行=%d fields_ok=%s" % (ok2, info2["attempts"], len(added), fields_ok))

    # ---- T5 调用方门禁：失败不得 mark_escalated ----
    class StubWC:
        def __init__(self):
            self.marks = 0
        def load_status(self, cfg):
            return {"TSK-X": {"streak": 2, "escalated": False, "wake_id": "w-mock"}}
        def should_escalate(self, tid, cfg):
            return True
        def bump_streak(self, tid, cfg, now=None):
            return None
        def mark_escalated(self, tid, cfg):
            self.marks += 1
            return True

    def run_case(fail):
        stub = StubWC()
        cb.wake_core = stub
        cb._resend_pending.clear()
        cb._resend_pending.append(({"id": "TSK-X", "title": "x"}, "w-mock", 60))
        orig = cb._escalate
        cb._escalate = lambda tid, row, cfg=None, runner=None: ((not fail), {"attempts": 3, "rc": 0 if not fail else 20, "wake_id": "w-mock"})
        try:
            cb.commit_delivered_wakes({"enabled": True}, 0)
        finally:
            cb._escalate = orig
        return stub.marks

    marks_fail = run_case(True)
    marks_ok = run_case(False)
    check("T5 升级失败不置 escalated、成功才置", marks_fail == 0 and marks_ok == 1,
          "失败时 mark=%d / 成功时 mark=%d" % (marks_fail, marks_ok))
    cb.wake_core = wc

    # ---- T6 闭环复位 ----
    td = tempfile.mkdtemp(prefix="wake0409-")
    cfg = {"enabled": True, "status_path": os.path.join(td, "status.json")}
    wc.record_wake("TSK-Y", "periodic", cfg, now=1000)
    wc.mark_escalated("TSK-Y", cfg)
    e1 = wc.load_status(cfg)["TSK-Y"]["escalated"]
    wc.close_wake("TSK-Y", {"wake_id": "x"}, "executed", cfg, now=2000)
    e2 = wc.load_status(cfg)["TSK-Y"]
    check("T6 闭环（executed）后 escalated 复位为 False", e1 is True and e2.get("escalated") is False,
          "mark 后=%s / 闭环后=%s state=%s" % (e1, e2.get("escalated"), e2.get("state")))

    bad_n = len([r for r in results if not r[1]])
    print("\nTOTAL: %d/%d PASS" % (len(results) - bad_n, len(results)))
    return 1 if bad_n else 0


if __name__ == "__main__":
    sys.exit(main())
