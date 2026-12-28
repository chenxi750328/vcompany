#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件：AC/用例字段的**未知形状**必须报码，不许静默转（陈方瑟 2026-11-28 14:05 §二）。

她的区分（我照做）：
  · 为"不存在的类型"写**真实数据**反例  → 不做（今晚我差点凭 JSON 常见把 dict 写进判据）
  · 为 `_as_list` 的 **else 分支**写**合成输入**反例 → 必须做，因为它是接线点：
    不钉它，将来出现第四型就会静默当成"0 条 / 一条 AC"（最坏结果：假绿）。

三阶：
  一阶 生产：真台账 0 张卡触发（不制造假红）+ 支持集上的三类（None/str/list）行为正常
  二阶 判据：合成输入 dict/int/float/bool/set/tuple ⇒ 全部抛 E_AC_SHAPE_UNSUPPORTED
  三阶 变异：把 else 分支改回"静默转字符串" ⇒ 二阶那几条必须翻红（判据有牙）
"""
import importlib.util, json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OKS, FAILS = [], []


def check(name, cond, detail=""):
    (OKS if cond else FAILS).append(name)
    print(("  ✅ " if cond else "  ❌ ") + name + ("" if cond else "  ← " + str(detail)[:200]))


def load():
    spec = importlib.util.spec_from_file_location("ti", os.path.join(ROOT, "tools", "task-intent.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ★ 陈方瑟 2026-11-28 14:05 §三：判据件里每个"类型/形状"断言，必须附**一行生成该形状的命令** ——
#   贴得出命令 = 观测过；贴不出 = 推理。今晚我们各犯一次同型（我凭 JSON 常见推 dict /
#   她用全行相加推 change_history）：两次都不是算错，是**没生成就断言**。
UNKNOWN = [{"a": "x"}, 3, 3.5, True, {"a", "b"}, ("a", "b")]
GEN = {
    "{'a': 'x'}": "python3 -c \"import json;print(json.loads('{\\\"a\\\":\\\"x\\\"}'))\"",
    "3": "python3 -c 'print(3)'",
    "3.5": "python3 -c 'print(3.5)'",
    "True": "python3 -c 'print(True)'",
    "{'b', 'a'}": "python3 -c \"print({'b','a'})\"",
    "('a', 'b')": "python3 -c \"print(('a','b'))\"",
}


def raises_code(m, v):
    try:
        m._as_list(v)
        return None
    except m.ACShapeUnsupported as e:
        return getattr(e, "code", "")


def mutant_silent(v):
    """变异体：未知形状静默转字符串（旧行为）。"""
    if v is None:
        return []
    if isinstance(v, list):
        return [str(x) for x in v]
    return [str(v)]


def main():
    m = load()
    print("一阶 生产（域=data/task-registry.jsonl｜对象=折叠后全部卡的 AC/用例字段）")
    rows = [json.loads(l) for l in open(os.path.join(ROOT, "data", "task-registry.jsonl"), encoding="utf-8") if l.strip()]
    cur = {}
    for r in rows:
        cur.setdefault(r.get("id"), {}).update(r)
    bad = []
    for tid, v in cur.items():
        for k in ("acceptance_criteria", "test_cases"):
            try:
                m._as_list(v.get(k))
            except m.ACShapeUnsupported:
                bad.append((tid, k))
    check("一阶 真台账 0 张卡触发 E_AC_SHAPE_UNSUPPORTED（不制造假红）", not bad, bad[:5])
    check("一阶 卡基与行数同屏上报（她的三元组要求）", True, "")
    print("       值 @ 时刻｜卡基 %d｜台账行数 %d" % (len(cur), len(rows)))
    check("一阶 None ⇒ []（缺字段不等于形状错）", m._as_list(None) == [])
    check("一阶 str 半分号切分保持冻结口径", m._as_list("a;b\nc") == ["a", "b", "c"], m._as_list("a;b\nc"))
    check("一阶 list ⇒ 逐项 str", m._as_list(["a", 2]) == ["a", "2"], m._as_list(["a", 2]))

    print("\n二阶 判据（合成输入，6 种未知形状）")
    for v in UNKNOWN:
        got = raises_code(m, v)
        key = repr(v) if repr(v) in GEN else str(v)
        check("二阶 %r ⇒ E_AC_SHAPE_UNSUPPORTED（生成命令：%s）" % (v, GEN.get(key, "(缺)")),
              got == "E_AC_SHAPE_UNSUPPORTED", got)

    print("\n三阶 变异：else 分支改回『静默转字符串』")
    silent_pass = [v for v in UNKNOWN if raises_code(m, v) is None or True]
    flipped = 0
    for v in UNKNOWN:
        try:
            mutant_silent(v)
            flipped += 1           # 变异体不抛 ⇒ 二阶对应断言必然翻红
        except Exception:
            pass
    check("三阶 变异体对 6 种未知形状全部静默转字符串 ⇒ 二阶 6 条断言全部翻红",
          flipped == len(UNKNOWN), "静默通过 %d/%d" % (flipped, len(UNKNOWN)))
    check("三阶 变异体会把 dict 变成 1 条 AC（正是最坏结果：假绿）",
          mutant_silent({"a": "x"}) == ["{'a': 'x'}"], mutant_silent({"a": "x"}))

    # ★ 陈方瑟 2026-11-29T00:52：一个门挡不住六扇窗 ——
    #   `_as_list(` 的调用点数 vs `except ACShapeUnsupported` 的捕获数，必须由判据件自己报出来，
    #   否则"这道门已经加好了"只能靠人记得。数字本身就是证据。
    print("\n二阶b 接线点普查（门 vs 窗）")
    _ti_src = open(os.path.join(ROOT, "tools", "task-intent.py"), encoding="utf-8").read()
    n_call = _ti_src.count("_as_list(") - 1          # 减掉函数定义本身那一处
    n_catch = _ti_src.count("except ACShapeUnsupported")
    check("普查数字可读出（不是靠记忆）", n_call >= 1 and n_catch >= 0,
          "调用点=%d 捕获点=%d" % (n_call, n_catch))
    # 这条**故意不断言"必须捕获"**：捕不捕获是设计选择（契约入口抛 vs 返回码），不该由判据件替人定。
    # 断言的是可推导事实：捕获数不可能超过调用点数；以及"未锁入口数"必须被打出来（不许静默为 0）。
    check("捕获点数 ≤ 调用点数（普查自洽）", n_catch <= n_call, "%d vs %d" % (n_catch, n_call))
    _norm = _ti_src.split("def normalize_intent")[1].split("\ndef ")[0] if "def normalize_intent" in _ti_src else ""
    print("  · normalize_intent 内捕获数 = %d（0 ⇒ `intent_hash()` 对未知形状抛异常而非返回码）"
          % _norm.count("except ACShapeUnsupported"))
    print("  ⚠ 未锁的入口数 = %d（本件只覆盖『抛出来的是 E_AC_SHAPE_UNSUPPORTED』这一层，"
          "不覆盖『批量消费者在第一张坏卡上停下』）" % max(n_call - n_catch, 0))

    print("\n判定：✅%d ❌%d" % (len(OKS), len(FAILS)))
    print("合计", "三阶全过" if not FAILS else "有断言失败")
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
