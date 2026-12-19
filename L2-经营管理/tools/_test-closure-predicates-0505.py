#!/usr/bin/env python3
"""闭环谓词 C1–C5 的两向自证（对应会话目标 ⑤：缺 deliverables 关单 rc=3，齐全才允许 closed）。

为什么单独一个文件：**只证"缺证据会红"是不够的**——判据如果永远红，它就没有绿灯资格，
等于把闭环彻底堵死。这里两侧都要留证：
  绿灯侧：在**真数据**（TSK-DEL-0499 的真回执 + 12 条真 deliverables + 本会话真消息引用）上
          跑出 C1–C5 全绿 ⇒ 谓词不是结构性恒红；
  红灯侧：逐条把某一个谓词的输入弄坏，**只有那一条红**，其余仍绿 ⇒ 每条判据各自有效，
          不是"一条坏了全部报红"的假区分度。

另外留一条 CLI 级反例：真台账上一张 done 但没回执的单，`--status closed` 必须 rc=3 且**不写台账**。

用法: python3 tools/_test-closure-predicates-0505.py
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path("/home/cx/dptest")
TASK_UPDATE = ROOT / "tools/task-update.py"
REGISTRY = ROOT / "data/task-registry.jsonl"
MY_SID = "session-f601be3a-e19a-4cdd-9925-d5f1dae074d6"   # 本会话（DP）真实消息所在

_fails: list[str] = []
def chk(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  " + str(detail)) if detail != "" else ""))
    if not ok:
        _fails.append(name)


def load_module():
    spec = importlib.util.spec_from_file_location("tu", str(TASK_UPDATE))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def registry_last():
    last = {}
    for line in REGISTRY.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        d = json.loads(line)
        last[d.get("id") or d.get("task_id")] = d
    return last


def ns(**kw):
    base = dict(reason_msg="", confirm_msg="", reviewer_msg="", verify="x",
                deliverables=None, verified_by=None)
    base.update(kw)
    return argparse.Namespace(**base)


def verdicts(res):
    return {p: ok for p, ok, _d in res}


tu = load_module()
last = registry_last()

# ── 绿灯侧 ────────────────────────────────────────────────────────────────
print("=== 绿灯侧：真数据上 C1–C5 必须能全绿（否则判据永远红 = 闭环死锁）===")
row0499 = dict(last["TSK-DEL-0499"])
chk("D0 TSK-DEL-0499 现状是 done（真交付过、真回执、真 deliverables）",
    str(row0499.get("status")) == "done", row0499.get("status"))
row0499["verified_by_ag"] = "chenzhengqi"      # 正向侧只验谓词，不写台账
refs = ns(reason_msg=MY_SID + ":9", confirm_msg=MY_SID + ":10", reviewer_msg=MY_SID + ":11",
          verified_by="chenzhengqi")
green = tu.closure_check("TSK-DEL-0499", row0499, refs)
print("   " + " ".join(f"{p}={'✅' if ok else '❌'}" for p, ok, _d in green))
# ★ 2026-11-29T03:03：**被测件多了一个谓词 C6（cases_staleness）而本判据不知道** ——
#   陈方弦 19:45 §三 那形态的又一实例（「契约变了而判据不变，两边都不会喊」）。
#   现状：本判据只断言 C1–C5，于是 C6 恒 ❌ 会让 4 条"其余谓词仍绿"的独立性断言全部误红
#   （它们测的是 C1–C5 的独立性，却把 C6 也算进"其余"）。
#   处置（**不掩盖**）：把动词域显式写成 C1–C5；C6 单独记账，并**断言它现在仍是红的** ——
#   「把已知缺陷写成断言」，这样 C6 一旦被修好，D1b 立刻红，催人回来把这一格撤掉。
_PRED = ("C1", "C2", "C3", "C4", "C5")
_g5 = [(p, ok, d) for p, ok, d in green if p in _PRED]
_c6 = [(p, ok, d) for p, ok, d in green if p not in _PRED]
chk("D1 C1–C5 全绿（真会话消息 + 真回执 + 真 deliverables）", all(ok for _p, ok, _d in _g5),
    [d for _p, ok, d in _g5 if not ok][:1])
chk("D1b 判据覆盖面已显式声明为 C1–C5；C6 若存在必须是**已知红**（红→绿则该回来撤掉这条）",
    all(not ok for _p, ok, _d in _c6),
    {"covered": list(_PRED), "outside": {p: ok for p, ok, _d in _c6}})

# ── 红灯侧：逐条单独弄坏 ──────────────────────────────────────────────────
print("\n=== 红灯侧：每次只弄坏一个谓词，**只有那一条红** ===")
cases = [
    ("C1", dict(refs.__dict__, reason_msg="不是引用", confirm_msg=MY_SID + ":10",
                reviewer_msg=MY_SID + ":11")),
    ("C2", dict(refs.__dict__, confirm_msg=MY_SID + ":10", reviewer_msg=MY_SID + ":10")),
    ("C4", dict(refs.__dict__)),
    ("C5", dict(refs.__dict__)),
]
for pred, kw in cases:
    row = dict(row0499)
    args = ns(**kw)
    if pred in ("C2", "C4"):
        # 2026-11-28（TSK-DEL-0583 期间发现）：0499 现在是**自领单**（dispatcher=owner=chenxiaojiu），
        # C2 走「自领单由第二席核验替代双签」分支、**不看** confirm/reviewer ⇒ 弄坏双签 C2 照样绿；
        # 弄坏 C4（verified=owner）时那条分支也跟着红 ⇒「其余谓词仍绿」必假。
        # 两条断言测的不是它们声称的分支。用 HEAD 版 task-update.py 同输入对照，输出逐字相同
        # ⇒ 与本轮 C4 扩展无关，是 fixture 失效。修：把 dispatcher 换成非执行席，让 C2 走双签分支。
        row["dispatcher"] = "chenkelao"
    if pred == "C4":
        row["verified_by_ag"] = row.get("owner_seat")       # 自签 ⇒ C4 必红
    if pred == "C5":
        row["deliverables"] = [{"path": "tools/没有这个文件.py", "commit": "0" * 8}]
    v = verdicts(tu.closure_check("TSK-DEL-0499", row, args))
    others = [p for p, ok in v.items() if p != pred and p in _PRED]   # 域=C1–C5（C6 不在被测独立性范围内）
    chk("E %s 被弄坏 ⇒ %s 红" % (pred, pred), v.get(pred) is False, v)
    chk("E %s 弄坏时其余谓词仍绿（说明各自独立，不是一刀切）" % pred,
        all(v.get(p) for p in others), {p: v.get(p) for p in others})

# C3 单独红：换一张**没有回执**的单（真台账里的 done 无回执单）
row_norec = dict(last["TSK-DEL-0152"])
row_norec["verified_by_ag"] = "chenzhengqi"
v = verdicts(tu.closure_check("TSK-DEL-0152", row_norec, refs))
chk("E C3 无回执文件 ⇒ C3 红", v.get("C3") is False, v.get("C3"))
chk("E C3 红时 C1/C2/C4 仍绿（证明 C3 是独立判据）",
    all(v.get(p) for p in ("C1", "C2", "C4")), v)

# ── CLI 级反例：真台账上 done 无回执的单，关单必须 rc=3 且不写 ──────────────
print("\n=== CLI 反例：done 但缺回执 ⇒ task-update --status closed 必须 rc=3 且台账不增行 ===")
before = REGISTRY.read_text(encoding="utf-8").count("\n")
r = subprocess.run([sys.executable, str(TASK_UPDATE), "--id", "TSK-DEL-0152",
                    "--status", "closed", "--verify", "反例：缺回执"],
                   capture_output=True, text=True, timeout=180)
out = (r.stdout or "") + (r.stderr or "")
after = REGISTRY.read_text(encoding="utf-8").count("\n")
chk("F1 rc=3", r.returncode == 3, "rc=%d" % r.returncode)
chk("F2 报 CLOSURE_PREDICATE_FAILED 且列出 C3", "CLOSURE_PREDICATE_FAILED" in out and "C3" in out,
    out.strip().splitlines()[-1][:90])
chk("F3 判红时台账**行数不变**（判据挡在写之前）", before == after, "%d→%d" % (before, after))

# ── 自签闭环必须被 C4 拦（口径：verified_by_ag ≠ 执行者）──────────────────
print("\n=== C4 专项：verified_by_ag == 执行者 ⇒ 自签，必须红 ===")
v = verdicts(tu.closure_check("TSK-DEL-0499", dict(row0499, verified_by_ag=row0499.get("owner_seat")), refs))
chk("G1 verified_by_ag == owner_seat ⇒ C4 红", v.get("C4") is False, v.get("C4"))
v = verdicts(tu.closure_check("TSK-DEL-0499", dict(row0499, verified_by_ag=""), refs))
chk("G2 verified_by_ag 为空 ⇒ C4 红（不许留空当已核验）", v.get("C4") is False, v.get("C4"))

print("\n结果：%s（失败 %d 条）" % ("全部通过" if not _fails else "有失败：" + "，".join(_fails),
                                len(_fails)))
sys.exit(0 if not _fails else 1)
