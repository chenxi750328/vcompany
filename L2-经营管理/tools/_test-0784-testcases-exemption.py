#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-0784-testcases-exemption.py — TSK-DEC-0784=A 的判据件（正反用例 + 三阶自证）

被测物：`tools/task-intent.py::exemption_decision` / `check_intent_complete`
配置真源：`config/gates/test_cases_exemption.json`

口径（本席 2026-11-30）：
- **一阶** 正控：命中白名单 ⇒ 豁免生效（test_cases 错误消失）
- **二阶** 负控：每一条铁律都有一个「故意造坏 ⇒ 必须红」的场景
- **三阶** 改实现：把 `exemption_decision` 打成恒 True ⇒ 负控必须变红（证明这些检查真的承重）

退出码：0 全绿 / 1 有红
用法：python3 tools/_test-0784-testcases-exemption.py [-v]
"""
from __future__ import annotations
import importlib.util, json, os, sys, tempfile

ROOT = "/home/cx/dptest"
TI_PATH = os.path.join(ROOT, "tools", "task-intent.py")
VERBOSE = "-v" in sys.argv

_spec = importlib.util.spec_from_file_location("task_intent_0784", TI_PATH)
ti = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ti)

RESULTS = []


def chk(name: str, ok: bool, detail: str = ""):
    RESULTS.append((name, ok, detail))
    if VERBOSE or not ok:
        print(("  ✅ " if ok else "  ❌ ") + name + (("  ← " + detail) if detail else ""))


def write_cfg(obj_or_text) -> str:
    fd, p = tempfile.mkstemp(suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        if isinstance(obj_or_text, str):
            fh.write(obj_or_text)
        else:
            json.dump(obj_or_text, fh, ensure_ascii=False)
    return p


def entry(**kw):
    base = {"sub_type": "机制落地", "judged_by": "chenxiaojiu",
            "judged_at": "2026-11-30T20:30:00+08:00", "review_by": "2026-12-30T00:00:00+08:00"}
    base.update(kw)
    return base


AC_MECH = (
    "AC1 python3 tools/task-intent.py --task X --check-intent ⇒ rc=0 才算通过\n"
    "AC2 负控：删掉 tools/task-intent.py:286 的豁免分支 ⇒ 必须红 rc=20\n"
)


def card(**kw):
    """一张「判据/机制类」卡：AC 有机械判据、test_cases 为空。"""
    r = {"id": "TSK-DEL-9999", "title": "判据类卡样例",
         "acceptance_criteria": AC_MECH, "test_cases": None, "sub_type": "机制落地"}
    r.update(kw)
    return r


def with_cfg(path, row, now="2026-11-30T21:00:00+08:00"):
    old = ti.EXEMPT_CONFIG
    ti.EXEMPT_CONFIG = path
    try:
        d = ti.exemption_decision(row, now=now)
        p = ti.check_intent_complete(row)
    finally:
        ti.EXEMPT_CONFIG = old
    return d, p


def has_tc_err(probs) -> bool:
    return any("无 test_cases" in x for x in probs)


# ══════════════════════════════════════════════════════════════════════
# 一阶：正控 —— 机制真的能开
# ══════════════════════════════════════════════════════════════════════
print("一阶 · 正控")
p_ok = write_cfg({"entries": [entry()]})
d, pr = with_cfg(p_ok, card())
chk("T1 命中白名单 + 四字段齐全 ⇒ 豁免生效", d["exempt"] and not has_tc_err(pr),
    "reason=%s probs=%s" % (d["reason"], pr))
chk("T1b 理由里点名判定人与复查时刻", "chenxiaojiu" in d["reason"] and "2026-12-30" in d["reason"], d["reason"])

# 回归：有 test_cases 的卡行为完全不变 —— 豁免函数**根本不被调用**（不是"调用了但返回否"）
called = {"n": 0}
_orig_ed = ti.exemption_decision


def _counting(row, now=None):
    called["n"] += 1
    return _orig_ed(row, now=now)


ti.exemption_decision = _counting
try:
    old = ti.EXEMPT_CONFIG
    ti.EXEMPT_CONFIG = p_ok
    try:
        pr2 = ti.check_intent_complete(card(test_cases=["跑 python3 tools/x.py:12 ⇒ rc=0"]))
    finally:
        ti.EXEMPT_CONFIG = old
finally:
    ti.exemption_decision = _orig_ed
chk("T2 有 test_cases 的卡：无新增错误，且豁免分支一次都没被调用",
    pr2 == [] and called["n"] == 0, "probs=%s calls=%d" % (pr2, called["n"]))

# ══════════════════════════════════════════════════════════════════════
# 二阶：负控 —— 每条铁律都必须能红
# ══════════════════════════════════════════════════════════════════════
print("二阶 · 负控")

# ③ 默认拒绝：空白名单
p_empty = write_cfg({"entries": []})
d, pr = with_cfg(p_empty, card())
chk("T3 空白名单 ⇒ 不豁免且仍报无 test_cases", (not d["exempt"]) and has_tc_err(pr), d["reason"])

# ③ 默认拒绝：配置不存在
d, pr = with_cfg("/tmp/__nope_0784__.json", card())
chk("T4 配置不存在 ⇒ 不豁免（默认拒绝）", (not d["exempt"]) and has_tc_err(pr), d["reason"])

# ③ 默认拒绝：坏 JSON（不许抛异常、不许当全豁免）
p_bad = write_cfg("{ this is not json ")
d, pr = with_cfg(p_bad, card())
chk("T5 配置坏 JSON ⇒ 不豁免且不抛异常", (not d["exempt"]) and has_tc_err(pr), d["reason"])

# ④ 闭集精确匹配
p_list = write_cfg({"entries": [entry(sub_type="机制落地")]})
d, pr = with_cfg(p_list, card(sub_type="机制"))
chk("T6 子串不算：entry=机制落地 / 卡=机制 ⇒ 仍红", (not d["exempt"]) and has_tc_err(pr), d["reason"])
d, pr = with_cfg(p_list, card(sub_type="机制落地X"))
chk("T6b 前缀不算：卡=机制落地X ⇒ 仍红", (not d["exempt"]) and has_tc_err(pr), d["reason"])

# ② 复查时刻到期 ⇒ 失效
p_exp = write_cfg({"entries": [entry(review_by="2026-11-30T20:00:00+08:00")]})
d, pr = with_cfg(p_exp, card(), now="2026-11-30T21:00:00+08:00")
chk("T7 复查时刻已过 ⇒ 不豁免（EXEMPT_EXPIRED）", (not d["exempt"]) and "EXPIRED" in d["reason"], d["reason"])
d7, _ = with_cfg(p_exp, card(), now="2026-11-30T19:00:00+08:00")
chk("T7b 同一配置在到期前仍生效（边界两侧都验）", d7["exempt"], d7["reason"])

# 撤销手段之一：retired_at
p_ret = write_cfg({"entries": [entry(retired_at="2026-11-30T20:30:00+08:00")]})
d, pr = with_cfg(p_ret, card())
chk("T8 retired_at 非空 ⇒ 立即失效（撤销手段可机判）", (not d["exempt"]) and "RETIRED" in d["reason"], d["reason"])

# ① 判定人缺失 ⇒ 该条不生效（"谁能判它属于该类"不许留空）
for miss in ("judged_by", "judged_at", "review_by"):
    e = entry()
    e[miss] = ""
    d, pr = with_cfg(write_cfg({"entries": [e]}), card())
    chk("T9 缺 %s ⇒ 该条不生效" % miss, (not d["exempt"]) and "INCOMPLETE" in d["reason"], d["reason"])

# ⑤ 豁免不是免判据
AC_VAGUE = "AC1 见附件。\nAC2 按需处理。"
d, pr = with_cfg(p_list, card(acceptance_criteria=AC_VAGUE))
chk("T10 AC 无机械判据 ⇒ 不豁免", (not d["exempt"]) and "NOT_MECHANICAL" in d["reason"], d["reason"])

# ⑤ 自不豁免：豁免机制自身的卡 / 受益卡
for rid in ("TSK-DEC-0784", "TSK-DEL-0523"):
    d, pr = with_cfg(p_list, card(id=rid))
    chk("T11 自不豁免：%s 即使命中白名单也仍红" % rid,
        (not d["exempt"]) and "SELF_FORBIDDEN" in d["reason"] and has_tc_err(pr), d["reason"])

# 真值快照：当前仓库里的真配置必须仍是"空白名单"或每条都四字段齐全
real = json.load(open(os.path.join(ROOT, "config", "gates", "test_cases_exemption.json"), encoding="utf-8"))
bad = [e for e in real.get("entries", []) if [k for k in ti.EXEMPT_REQUIRED if not str(e.get(k) or "").strip()]]
chk("T12 真配置自身合规：每条 entry 四字段齐全", not bad, "坏 entry 数=%d" % len(bad))
d_real, _ = with_cfg(os.path.join(ROOT, "config", "gates", "test_cases_exemption.json"),
                     card(id="TSK-DEL-0523", sub_type="TEST-FIX"))
chk("T13 真配置下 0523 仍不豁免（未裁前不许自动解锁）", not d_real["exempt"], d_real["reason"])

# ══════════════════════════════════════════════════════════════════════
# 三阶：改实现 ⇒ 负控必须变红（证明检查承重，不是摆设）
# ══════════════════════════════════════════════════════════════════════
print("三阶 · 改实现（负控是否承重）")
_orig = ti.exemption_decision
ti.exemption_decision = lambda row, now=None: {"exempt": True, "reason": "MUTANT_ALWAYS_TRUE",
                                               "sub_type": row.get("sub_type"), "entry": None}
try:
    mut = {}
    mut["空白名单仍报错"] = not has_tc_err(ti.check_intent_complete(card()))
    mut["坏 JSON 仍报错"] = not has_tc_err(ti.check_intent_complete(card()))
    mut["子串不算"] = not has_tc_err(ti.check_intent_complete(card(sub_type="机制")))
    mut["0523 自不豁免"] = not has_tc_err(ti.check_intent_complete(card(id="TSK-DEL-0523")))
finally:
    ti.exemption_decision = _orig

red = [k for k, gone in mut.items() if gone]  # gone=True 表示"错误消失了" = 负控失效
chk("T14 恒放行的假实现会让全部 4 条负控失效（证明检查承重）", len(red) == 4,
    "失效的负控=%s" % red)
chk("T15 恢复真实现后 T3/T6/T11 重新变红（可逆）",
    all(has_tc_err(with_cfg(p_empty, card())[1]) for _ in [0]) and
    has_tc_err(with_cfg(p_list, card(sub_type="机制"))[1]) and
    has_tc_err(with_cfg(p_list, card(id="TSK-DEL-0523"))[1]))

# ══════════════════════════════════════════════════════════════════════
ok = sum(1 for _, o, _ in RESULTS if o)
bad_n = len(RESULTS) - ok
print("\n结果：✅%d ❌%d" % (ok, bad_n))
if bad_n:
    for n, o, d in RESULTS:
        if not o:
            print("  ❌ %s  ← %s" % (n, d))
    sys.exit(1)
sys.exit(0)
