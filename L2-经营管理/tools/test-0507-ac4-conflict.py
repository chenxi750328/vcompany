#!/usr/bin/env python3
"""TSK-DEL-0507 AC4 复现 + 判据冲突取证（陈正齐 2026-11-29）

背景：0507 的 note 说「bug 已修，AC1 复现不成立」——那只证明了症状（0466/0467 都 True）。
本脚本测 AC4 三向自证，发现 AC4-b 不满足，并定位到根因是**两张卡的判据冲突**：
  · 0507 AC4-b：trigger_category 不在声明集 ⇒ 必须被过滤（不得静默）
  · TSK-DEL-0561：「分类本身就是上台理由」⇒ pending DEC 卡必须可见（不管 trigger_category）
  · 实现 `_is_dec_pending_row` 优先于 trigger_category 检查 ⇒ 按 0561 走，0507 的 AC4-b 落空

用法：python3 tools/test-0507-ac4-conflict.py
退出码：0 = 三向全绿（无冲突）／1 = AC4-b 不满足（冲突存在，需裁定）
"""
import importlib.util
import json
import os
import sys

BASE = "/home/cx/dptest"
_SPEC = importlib.util.spec_from_file_location("apt", os.path.join(BASE, "tools", "auto-president-todo.py"))
apt = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(apt)

BASE_ROW = {
    "id": "TSK-DEC-SYNTH", "status": "pending", "category": "DEC",
    "trigger_category": "UNCLASSIFIED_RULING_REQUEST", "sub_type": "DEC-RULING",
    "options": [{"k": "A"}, {"k": "B"}, {"k": "C"}], "note": "合成卡", "title": "",
}
results = []


def check(name, ok, detail):
    results.append((name, ok, detail))
    print("  %s %s" % ("✅" if ok else "❌", name))
    for line in detail.splitlines():
        print("       " + line)


print("=" * 68)
print("AC4-a：标题不含「请裁」但 trig ∈ 声明集 ⇒ 必须上板")
r = dict(BASE_ROW, title="今晚 8 条判据口径要不要写进注入规则（R11–R18）？")
w, rule = apt.is_board_worthy(r), apt.board_filter_rule(r)
check("AC4-a", w is True and rule is None,
      "is_board_worthy=%s（期望 True）｜board_filter_rule=%s（期望 None）" % (w, rule))

print()
print("=" * 68)
print("AC4-b：trig 不在声明集 ⇒ 必须被过滤且打印 skip 原因")
r2 = dict(BASE_ROW, id="TSK-DEC-BOGUS", trigger_category="NOT_A_DECLARED_CATEGORY",
          title="随便什么标题没有关键词")
w2, rule2 = apt.is_board_worthy(r2), apt.board_filter_rule(r2)
check("AC4-b", w2 is False and rule2 is not None,
      "is_board_worthy=%s（期望 False）｜board_filter_rule=%s（期望非 None）\n"
      "⇒ 实际走了 _is_dec_pending_row（status=pending + category=DEC）兜底，\n"
      "   trigger_category 根本未被检查 ⇒ 0507 的 AC4-b 落空" % (w2, rule2))

print()
print("=" * 68)
print("AC4-c：0466/0467 修后必须 True/True（AC1 症状已消失）")
last = {}
for ln in open(os.path.join(BASE, "data", "task-registry.jsonl"), encoding="utf-8", errors="ignore"):
    ln = ln.strip()
    if not ln:
        continue
    try:
        x = json.loads(ln)
    except Exception:
        continue
    if x.get("id"):
        last[x["id"]] = x
c_ok, c_detail = True, []
for tid in ("TSK-DEC-0466", "TSK-DEC-0467"):
    row = last.get(tid)
    if not row:
        c_ok = False
        c_detail.append("%s 不在台账" % tid)
        continue
    v = apt.is_board_worthy(row)
    c_ok = c_ok and v is True
    c_detail.append("%s is_board_worthy=%s title=%s" % (tid, v, str(row.get("title"))[:40]))
check("AC4-c", c_ok, "\n".join(c_detail))

print()
print("=" * 68)
print("判据冲突取证（AC4-b 不满足的根因）")
print("  实现顺序（tools/auto-president-todo.py is_board_worthy）：")
print("    1) is_test_noise → 2) 终态过滤 → 3) _is_dec_pending_row(row) ⇒ **直接 True**")
print("    4) category/trigger_category ∈ PRESIDENT_TRIGGER_CATEGORIES → 5) 标题子串过滤")
print("  0507 AC4-b 要求在第 3 步之后仍按 trigger_category 过滤 ⇒ 与第 3 步互斥")
print("  TSK-DEL-0561 判据句：「可点」和「可见」是两件事；不能因为不可点，就让它不可见；")
print("                        禁止为减少不可见数把 pending 改成非 pending")
print("  ⇒ 两卡目标同为「不许静默消失」，但路径冲突：0507 按类别过滤 vs 0561 分类即可见")

failed = [n for n, ok, _ in results if not ok]
print()
print("=" * 68)
print("汇总：%s" % ("、".join("%s %s" % (n, "PASS" if ok else "FAIL") for n, ok, _ in results)))
if failed:
    print("⇒ 结论：AC4 未全部满足（%s FAIL）。0507 不可关单；AC4-b 与 TSK-DEL-0561 冲突，需编排器裁定走哪条口径。" % ",".join(failed))
    sys.exit(1)
print("⇒ 结论：AC4 三向全绿，0507 可进入核验。")
sys.exit(0)
