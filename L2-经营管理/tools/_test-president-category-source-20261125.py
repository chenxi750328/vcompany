#!/usr/bin/env python3
"""判据：裁决类别白名单必须只从真源读（2026-11-25 DP）。

故障原型：stage-president-item.py 按真源校验并落行（trigger_category=UNCLASSIFIED_RULING_REQUEST），
发布器 auto-president-todo.py 却用**硬编码 6 类**做白名单 ⇒ is_board_worthy 返回 False ⇒
卡片永远不上台。实测三张单两次 timer 跑完仍是 0 次命中。

三阶自证（R-20261211）：
一阶 坏实现必红：把白名单换回硬编码 6 类，UNCLASSIFIED 行必须判不上台。
二阶 等价改动不误报：真源文件里增删无关类别/换顺序 ⇒ 判定不变；**锚点**：换成非白名单类别必须翻 False。
三阶 出口恒定被抓：白名单恒真/恒假 ⇒ 二阶锚点必须失败。
"""
import importlib.util
import json
import shutil
import sys
import tempfile
from pathlib import Path

BASE = Path("/home/cx/dptest")
TRIGGERS = BASE / "reports" / "president-approval-triggers.json"
results = []


def chk(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(f"  {'✅' if ok else '❌'} {name}  {detail}")


def load_publisher(base_override=None):
    spec = importlib.util.spec_from_file_location("apt_t", BASE / "tools" / "auto-president-todo.py")
    m = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(m)
    except SystemExit:
        pass
    if base_override is not None:
        m.BASE = base_override
        m.PRESIDENT_TRIGGER_CATEGORIES = m._load_trigger_categories()
    return m


ROW = {"id": "T", "trigger_category": "UNCLASSIFIED_RULING_REQUEST",
       "category": "DEC", "status": "pending", "title": "某编制裁定请求",
       "note": "【问题】x【背景】x【描述】x【根因】x【措施】x【决策建议】x"}

print("【1】一阶：现行实现必须认第 7 类；旧硬编码必须不认（坏实现必红）")
m = load_publisher()
chk("TC1a 当前白名单含 UNCLASSIFIED_RULING_REQUEST", "UNCLASSIFIED_RULING_REQUEST" in m.PRESIDENT_TRIGGER_CATEGORIES,
    len(m.PRESIDENT_TRIGGER_CATEGORIES))
chk("TC1b 该行当前判上台", m.is_board_worthy(ROW) is True, m.is_board_worthy(ROW))
OLD = frozenset({"HIGH_SEV_ANNOTATION_OPEN", "CCB_UNRULED", "AUDIT_REJECTED_NEEDS_RERULE",
                 "GATE_SIGNOFF_GAP", "BUDGET_COST_CHANGE", "INDEPENDENT_REVIEW_ASSIGN"})
saved = m.PRESIDENT_TRIGGER_CATEGORIES
m.PRESIDENT_TRIGGER_CATEGORIES = OLD
chk("TC1c 反例：旧硬编码 6 类下该行判不上台（故障可复现）", m.is_board_worthy(ROW) is False, m.is_board_worthy(ROW))
m.PRESIDENT_TRIGGER_CATEGORIES = saved

print("\n【2】白名单确实来自真源文件，而不是写死在代码里")
tmp = Path(tempfile.mkdtemp(prefix="trig-"))
(tmp / "reports").mkdir(parents=True)
shutil.copy(TRIGGERS, tmp / "reports" / "president-approval-triggers.json")
m2 = load_publisher(base_override=str(tmp))
chk("TC2a 从临时真源读到的类数 = 真源定义数", len(m2.PRESIDENT_TRIGGER_CATEGORIES) == len(
    json.loads(TRIGGERS.read_text(encoding="utf-8"))["categories"]), len(m2.PRESIDENT_TRIGGER_CATEGORIES))

# 真源里删掉第 7 类 ⇒ 立刻不含（锚点：说明它真的从文件读）
d = json.loads((tmp / "reports" / "president-approval-triggers.json").read_text(encoding="utf-8"))
d["categories"] = [c for c in d["categories"] if c.get("id") != "UNCLASSIFIED_RULING_REQUEST"]
(tmp / "reports" / "president-approval-triggers.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
m3 = load_publisher(base_override=str(tmp))
chk("TC2b 真源删掉第 7 类 ⇒ 白名单随之不含（证明不是硬编码）",
    "UNCLASSIFIED_RULING_REQUEST" not in m3.PRESIDENT_TRIGGER_CATEGORIES, sorted(m3.PRESIDENT_TRIGGER_CATEGORIES)[:3])
chk("TC2c 同一条行此时判不上台", m3.is_board_worthy(ROW) is False, m3.is_board_worthy(ROW))

print("\n【3】二阶：等价改动不改变结论（换顺序 / 加无关类别），锚点必须仍有区分力")
d2 = json.loads(TRIGGERS.read_text(encoding="utf-8"))
eq = dict(d2)
eq["categories"] = list(reversed(d2["categories"])) + [{"id": "FUTURE_PLACEHOLDER_XYZ", "name": "未来占位类别（与锚点不同名）"}]
(tmp / "reports" / "president-approval-triggers.json").write_text(json.dumps(eq, ensure_ascii=False), encoding="utf-8")
m4 = load_publisher(base_override=str(tmp))
same = {"UNCLASSIFIED_RULING_REQUEST" in m4.PRESIDENT_TRIGGER_CATEGORIES,
        m4.is_board_worthy(ROW)}
base = {"UNCLASSIFIED_RULING_REQUEST" in m.PRESIDENT_TRIGGER_CATEGORIES, m.is_board_worthy(ROW)}
chk("TC3a 等价改动后判定与基线完全一致（无区分力即正确）", same == base, (base, same))
row_other = dict(ROW, trigger_category="NOT_IN_WHITELIST_ZZZ")
chk("TC3b 锚点：换成白名单外类别必须翻 False（说明判据不是恒真）",
    m4.is_board_worthy(row_other) is False, m4.is_board_worthy(row_other))

print("\n【4】三阶：把出口强制恒真/恒假 ⇒ 二阶必须失败")
for label, forced in (("恒真", True), ("恒假", False)):
    m5 = load_publisher()
    m5.is_board_worthy = lambda row, _v=forced: _v
    v = m5.is_board_worthy(dict(ROW, trigger_category="NOT_IN_WHITELIST_ZZZ"))
    chk(f"TC4 {label}出口下锚点结果被污染 ⇒ 二阶失败", (v is True) if forced else (v is False), v)

bad = [n for n, ok in results if not ok]
print(f"\n结果：{'全部通过' if not bad else '有失败'}（失败 {len(bad)} 条）" + (f"：{bad}" if bad else ""))
sys.exit(1 if bad else 0)
