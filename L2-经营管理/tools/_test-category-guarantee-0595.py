#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：上台前每张卡都必须带 category，且"未分类"必须是显式值不是缺键。

病（TSK-DEL-0595）：队列 449/486 行有分类（92%），上台后 31 张只剩 10 张有键（32%）。
缺键的卡"长得完全合法、只少一个键" —— 任何下游检测都不会报警，只有总裁看不见分类。

钉五件事：
  ① 缺键 ⇒ 补 `UNCLASSIFIED_RULING_REQUEST`（显式），并留 category_source=unclassified
  ② 空串 / 纯空格 也按缺键处理（"有键但空"与"没键"在台面上同形，都得补成显式值）
  ③ **已有非空值的卡一律不动**（补键不许覆盖触发器给的分类）
  ④ 非 dict 元素不许崩（台面历史里有坏行）
  ⑤ 变异：把"显式值"换成空串 ⇒ ① 必红（证明这条断言验的是"显式"，不是"有键就行"）
"""
import importlib.util
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "auto-president-todo.py")
OK = FAIL = 0


def ck(name, cond, detail=None):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ " + name)
    else:
        FAIL += 1
        print("  ❌ " + name + ("  ← " + str(detail) if detail is not None else ""))


def load():
    spec = importlib.util.spec_from_file_location("apt_0595", TOOL)
    m = importlib.util.module_from_spec(spec)
    sys.modules["apt_0595"] = m
    spec.loader.exec_module(m)
    return m


def main():
    m = load()
    f = getattr(m, "_ensure_card_categories", None)
    ck("0 被测函数存在（缺了就说明修复被回退了）", callable(f), f)
    if not callable(f):
        print("\n判据：✅%d ❌%d" % (OK, FAIL)); return 1

    print("\n[① 缺键 ⇒ 显式值 + 来源]")
    cards = [{"id": "A-1", "title": "x"}]
    has, filled = f(cards)
    ck("①-1 补了 1 张", (has, filled) == (0, 1), (has, filled))
    ck("①-2 值是 UNCLASSIFIED_RULING_REQUEST（不是空串）",
       cards[0].get("category") == "UNCLASSIFIED_RULING_REQUEST", cards[0].get("category"))
    ck("①-3 留了 category_source=unclassified",
       cards[0].get("category_source") == "unclassified", cards[0])

    print("\n[② 空串 / 空格也按缺键]")
    cards = [{"id": "A-2", "category": ""}, {"id": "A-3", "category": "   "}]
    _, filled = f(cards)
    ck("②-1 两张都被补", filled == 2, filled)
    ck("②-2 都变成显式值", all(c["category"] == "UNCLASSIFIED_RULING_REQUEST" for c in cards), cards)

    print("\n[③ 已有分类不许被覆盖]")
    cards = [{"id": "A-4", "category": "DEC"}, {"id": "A-5", "category": "CCB_UNRULED", "category_source": "row"}]
    has, filled = f(cards)
    ck("③-1 不动值", [c["category"] for c in cards] == ["DEC", "CCB_UNRULED"], cards)
    ck("③-2 不新增来源键", "category_source" not in cards[0], cards[0])
    ck("③-3 has=2 filled=0", (has, filled) == (2, 0), (has, filled))

    print("\n[④ 坏行不许崩]")
    try:
        has, filled = f([None, "字符串", 42, {"id": "A-6"}])
        ck("④-1 不崩且只补 dict", filled == 1, filled)
    except Exception as e:
        ck("④-1 不崩且只补 dict", False, "%s: %s" % (type(e).__name__, e))

    print("\n[⑤ 变异：显式值换成空串 ⇒ ①-2 必红]")
    src = open(TOOL, encoding="utf-8").read()
    mark = 'c["category"] = "UNCLASSIFIED_RULING_REQUEST"'
    ck("⑤-0 变异点存在（不是空变异）", mark in src, "")
    mut = os.path.join(BASE, "tools", "_mut-apt-0595.py")
    open(mut, "w", encoding="utf-8").write(src.replace(mark, 'c["category"] = ""', 1))
    try:
        spec = importlib.util.spec_from_file_location("apt_0595_mut", mut)
        mm = importlib.util.module_from_spec(spec)
        sys.modules["apt_0595_mut"] = mm
        spec.loader.exec_module(mm)
        cards = [{"id": "M-1"}]
        mm._ensure_card_categories(cards)
        ck("⑤-1 变异体补出空串 ⇒ 说明 ①-2 验的是『显式』这一个字",
           cards[0].get("category") == "", cards[0])
    finally:
        os.unlink(mut)

    print("\n[⑥ 现场：生产台面的覆盖率（读数，不是断言）]")
    try:
        d = json.load(open(os.path.join(BASE, "reviews-site/data/pending-rulings.json"), encoding="utf-8"))
        items = d.get("president_items") or []
        n = sum(1 for x in items if str(x.get("category") or "").strip())
        print("  ℹ️  台面 %d 张，带非空 category %d 张（%.1f%%）@ %s"
              % (len(items), n, 100.0 * n / max(1, len(items)), d.get("generated")))
    except Exception as e:
        print("  ℹ️  读不到台面：%s" % e)

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"judge_ok": FAIL == 0, "cases_ok": OK, "cases_fail": FAIL, "subject": TOOL},
                     ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
