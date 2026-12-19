#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：门禁遇到"卡形状不支持"必须**判不了**（有码、rc≠0、不崩），不许裸崩（陈方瑟 2026-11-29T03:42 §二）。

她自己量的两种结果（同一件事、两条入口、两个结论）：
  A `--test-cases-replace`（AC 是 int）：**数据已写、rc=20、码在、hash 值 null**
  B `--status`（AC 是 int）           ：**数据没写、rc=1、裸 Traceback、码不在**
⇒ 真态是「入口 2｜已修 1｜未修 1 = 50%」，而报告写的是「已修 2｜未修 0」——
  不是漏一处，是**分母没被审计**。本件把 B 那格钉成断言。

三阶：
  一阶 B 修好后：rc=20、code=E_GATE_UNJUDGEABLE、code_kind=expected、inner_codes 含 E_AC_SHAPE_UNSUPPORTED、
                 **账本零新增**、**stderr 无 Traceback**
  二阶 正常拒绝仍要是 TASK_GATE_BLOCKED（修法不许把"内容不合格"也改叫"判不了"）
  三阶 变异：把 _safe_check_agreement 的 catch 去掉 ⇒ B 必须重新裸崩（证明本件真的守在那一格）
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UPDATE = os.path.join(ROOT, "tools", "task-update.py")
GATE = os.path.join(ROOT, "tools", "task-gate.py")
OK, NG = [], []


def ck(n, c, d=""):
    (OK if c else NG).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← " + repr(d)) if d != "" else ""))


def card(ac, status="open", tid="TSK-DEL-TG1"):
    return {"id": tid, "category": "DEL", "origin": "test", "channel": "test", "title": "形状不支持卡",
            "status": status, "stage": "开发", "owner_seat": "chenxiaojiu",
            "dispatcher": "chenxiaojiu", "dispatcher_ag": "chenxiaojiu",
            "acceptance_criteria": ac, "test_cases": [{"name": "t1"}],
            "created_ts": "2026-11-29T04:00:00+08:00", "updated_ts": "2026-11-29T04:00:00+08:00"}


def _sid_of_owner():
    """端到端那格需要一个"就是 owner 的会话" —— 从 clones.json 现查，不硬编码。

    ★ 为什么要这一步（我第一版就栽在这）：沙箱里用 zeros 的 session id 时，门禁在**更早的
      所有权校验**就返回了，于是 `undecidable` 根本没机会被设置 —— 我的断言于是看到
      `TASK_GATE_BLOCKED`，看起来像"修法没生效"。**判据的输入若不在判据假设的那条路上，
      它给出的红/绿都不作数**（同族：入参形状与判据假设不一致 ⇒ 永远回答"放行"）。
    """
    try:
        d = json.load(open(os.path.join(ROOT, "config", "agnet", "clones.json"), encoding="utf-8"))
    except OSError:
        return ""
    for c in d.get("clones") or []:
        if str(c.get("ledger_actor") or "").startswith("chenxiaojiu") and c.get("sid_current"):
            return c["sid_current"]
    return ""


def run(rows, *args, tool=UPDATE, env_extra=None):
    d = tempfile.mkdtemp()
    p = os.path.join(d, "reg.jsonl")
    with open(p, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    env = dict(os.environ, TASK_REGISTRY=p,
               DSH_SESSION_ID=_sid_of_owner() or "session-00000000-0000-0000-0000-000000000000")
    if env_extra:
        env.update(env_extra)
    r = subprocess.run([sys.executable, tool] + list(args), capture_output=True, text=True, env=env, timeout=180)
    n_lines = 0
    try:
        with open(p, encoding="utf-8") as f:
            n_lines = sum(1 for _ in f)
    except OSError:
        pass
    shutil.rmtree(d, ignore_errors=True)
    try:
        j = json.loads(r.stdout)
    except Exception:
        j = {"_raw": (r.stdout or "")[-300:]}
    return r.returncode, j, n_lines, (r.stderr or "")


def main():
    print("一阶 A（单元，不依赖会话身份）：task_gate.check 遇 AC=int ⇒ undecidable=true + 内层码")
    import importlib.util as ilu
    sp = ilu.spec_from_file_location("tg", GATE)
    tg = ilu.module_from_spec(sp)
    sp.loader.exec_module(tg)
    res = tg.check("TSK-DEL-TG1", "in_progress", confirm_msg="", evidence_refs=[],
                   president_action_id="", reviewer_msg="", reason_msg="沙箱",
                   rows=[card(5)], path="/tmp/nonexistent-registry.jsonl",
                   superseded_by="", note="沙箱")
    ck("res.undecidable=true", res.get("undecidable") is True, res.get("undecidable"))
    ck("res.undecidable_codes 含 E_AC_SHAPE_UNSUPPORTED",
       "E_AC_SHAPE_UNSUPPORTED" in (res.get("undecidable_codes") or []), res.get("undecidable_codes"))
    ck("res.ok=false（判不了绝不当绿）", not res.get("ok"), res.get("ok"))

    print("\n一阶 B（端到端）：AC=int 时 --status 必须『判不了』，不许裸崩")
    rc, j, n, err = run([card(5)], "--id", "TSK-DEL-TG1", "--status", "in_progress", "--reason", "沙箱")
    _sid = _sid_of_owner()
    if not _sid:
        print("  ⏳ 不可判：clones.json 里找不到 owner 的会话 id ⇒ 端到端三格**不判**（既不算绿也不算红）")
    ck("rc=20（不是 1）", rc == 20, rc)
    ck("code=E_GATE_UNJUDGEABLE 且 code_kind=expected",
       j.get("code") == "E_GATE_UNJUDGEABLE" and j.get("code_kind") == "expected", (j.get("code"), j.get("code_kind")))
    ck("inner_codes 带 E_AC_SHAPE_UNSUPPORTED（内层码没被吞）",
       "E_AC_SHAPE_UNSUPPORTED" in (j.get("inner_codes") or []), j.get("inner_codes"))
    ck("undecidable=true（判不了 ≠ 不合格）", j.get("undecidable") is True, j.get("undecidable"))
    ck("账本零新增（门禁拦住了，没半写）", n == 1, n)
    ck("stderr 无 Traceback（裸崩已消）", "Traceback" not in err, err[-200:])

    print("\\n二阶 正常拒绝仍是 TASK_GATE_BLOCKED（修法不许把『不合格』改叫『判不了』）")
    rc2, j2, n2, _ = run([card("AC1 有内容但没有双签")], "--id", "TSK-DEL-TG1",
                        "--status", "in_progress", "--reason", "沙箱")
    ck("rc≠0 且 code=TASK_GATE_BLOCKED 且 code_kind=rejected",
       rc2 != 0 and j2.get("code") == "TASK_GATE_BLOCKED" and j2.get("code_kind") == "rejected",
       (rc2, j2.get("code"), j2.get("code_kind")))
    ck("且 undecidable 不为 true", j2.get("undecidable") is not True, j2.get("undecidable"))

    print("\\n三阶 变异：去掉 _safe_check_agreement 的 catch ⇒ B 必须重新裸崩")
    src = open(GATE, encoding="utf-8").read()
    mut = os.path.join(ROOT, "tools", "_mut-gate-%d.py" % os.getpid())
    m = re.search(r"def _safe_check_agreement\(task_intent, row\):.*?\n\n\n", src, re.S)
    assert m, "找不到 _safe_check_agreement"
    stub = ('def _safe_check_agreement(task_intent, row):\n'
            '    return task_intent.check_agreement(row)          # MUT：不捕获（=修前的行为）\n\n\n')
    open(mut, "w", encoding="utf-8").write(src[:m.start()] + stub + src[m.end():])
    try:
        # 变异体要能被 task-update import 到：把 task-update 里的 gate 路径指过去不现实，
        # 所以直接调变异体的 check()，再断言它抛异常（=裸崩的等价物）。
        import importlib.util as ilu
        sp = ilu.spec_from_file_location("gate_mut", mut)
        gm = ilu.module_from_spec(sp)
        sp.loader.exec_module(gm)
        try:
            gm.check("TSK-DEL-TG1", "in_progress", confirm_msg="", evidence_refs=[],
                     president_action_id="", reviewer_msg="", reason_msg="沙箱",
                     rows=[card(5)], path="/tmp/nonexistent-registry.jsonl",
                     superseded_by="", note="沙箱")
            raised = None
        except Exception as e:
            raised = type(e).__name__
        ck("变异体 check() 抛 ACShapeUnsupported（证明一阶的绿不是恒真）", raised == "ACShapeUnsupported", raised)
    finally:
        os.remove(mut)

    print("\\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
    return 0 if not NG else 1


if __name__ == "__main__":
    sys.exit(main())
