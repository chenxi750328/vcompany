#!/usr/bin/env python3
"""TSK-DEL-0507 复现脚本：标题词表静默过滤

AC1：同一张卡（category/trigger_category/sub_type/options/note 全同），
只改标题一个字（0466 无「请裁」 vs 0467 有「请裁」），is_board_worthy 结论是否翻转。

判据：
- 若 0466=False 且 0467=True ⇒ bug 存在（标题决定可见性）⇒ 本脚本红。
- 若 0466=True 且 0467=True ⇒ bug 已修（_is_dec_pending_row 兜底）⇒ 本脚本绿。

交付物：本脚本的原始输出（AC1 要求）。
"""
import importlib.util
import json
import os
import sys

WORKDIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, WORKDIR)

# ── 1. 加载 auto-president-todo.py（不执行 main） ──
APPT_PATH = os.path.join(WORKDIR, "tools", "auto-president-todo.py")
spec = importlib.util.spec_from_file_location("appt", APPT_PATH)
appt = importlib.util.module_from_spec(spec)
# 防止 import 时触发 main：设 __name__ 不是 __main__
spec.loader.exec_module(appt)
print(f"[load] auto-president-todo.py 加载成功")
print(f"[load] is_board_worthy = {appt.is_board_worthy}")
print(f"[load] _is_dec_pending_row = {appt._is_dec_pending_row}")
print(f"[load] PRESIDENT_TRIGGER_CATEGORIES = {appt.PRESIDENT_TRIGGER_CATEGORIES}")
print()

# ── 2. 取 0466 / 0467 两行台账 ──
REG = os.path.join(WORKDIR, "data", "task-registry.jsonl")
rows = {}
for ln in open(REG, encoding="utf-8"):
    ln = ln.strip()
    if not ln:
        continue
    try:
        d = json.loads(ln)
    except Exception:
        continue
    tid = d.get("id", "")
    if tid in ("TSK-DEC-0466", "TSK-DEC-0467"):
        rows[tid] = d  # 同 id 取最后一行

r0466 = rows.get("TSK-DEC-0466")
r0467 = rows.get("TSK-DEC-0467")
if not r0466 or not r0467:
    print(f"FAIL 未找到 0466/0467 台账行：0466={'有' if r0466 else '无'} 0467={'有' if r0467 else '无'}")
    sys.exit(1)

# ── 3. 逐字段对比（AC1③：除标题外全同） ──
print("=" * 60)
print("AC1③ 逐字段对比（除标题外应全同）")
print("=" * 60)
same_fields = []
diff_fields = []
for k in ("category", "trigger_category", "sub_type", "options", "note", "status"):
    v1 = r0466.get(k)
    v2 = r0467.get(k)
    if v1 == v2:
        same_fields.append(k)
    else:
        diff_fields.append(k)
print(f"  相同字段: {same_fields}")
print(f"  不同字段: {diff_fields}")
if diff_fields and diff_fields != ["note"]:
    print("  ⚠️ 除标题外还有差异字段，需人工核对")
else:
    print("  ✅ 除标题外字段全同（note 可能有微小差异，不影响判据）")
print()

# ── 4. 调 is_board_worthy ──
print("=" * 60)
print("AC1 核心：is_board_worthy 结果")
print("=" * 60)
res0466 = appt.is_board_worthy(r0466)
res0467 = appt.is_board_worthy(r0467)
print(f"  TSK-DEC-0466  title=「{r0466['title'][:50]}…」  is_board_worthy = {res0466}")
print(f"  TSK-DEC-0467  title=「{r0467['title'][:50]}…」  is_board_worthy = {res0467}")
print()

# ── 5. 辅助诊断：逐层判定 ──
print("=" * 60)
print("辅助诊断：逐层判定路径")
print("=" * 60)
for label, r in [("0466", r0466), ("0467", r0467)]:
    print(f"  [{label}]")
    print(f"    is_test_noise = {appt.is_test_noise(r)}")
    _st = str(r.get("status", "") or "").strip().lower()
    print(f"    status = '{_st}' (终态? {_st in ('superseded','withdrawn','expired','cancelled','canceled','closed','done')})")
    print(f"    _is_dec_pending_row = {appt._is_dec_pending_row(r)}")
    cat = str(r.get("category", "") or "").strip()
    trig = str(r.get("trigger_category", "") or "").strip()
    print(f"    category='{cat}' ∈ PRESIDENT_TRIGGER? {cat in appt.PRESIDENT_TRIGGER_CATEGORIES}")
    print(f"    trigger_category='{trig}' ∈ PRESIDENT_TRIGGER? {trig in appt.PRESIDENT_TRIGGER_CATEGORIES}")
    print()

# ── 6. 合成行测试：pending 状态 + 仅标题差异（0507 原始 bug 场景） ──
print("=" * 60)
print("合成行测试：pending 状态 + 仅标题差异（0507 原始 bug 场景）")
print("=" * 60)
# 用 0466 的行做基底，强制 status=pending，只改标题
base = dict(r0466)  # 浅拷贝
base["status"] = "pending"
base["id"] = "TSK-DEC-SYN-0466"

syn_no_qc = dict(base)   # 无「请裁」
syn_no_qc["title"] = "今晚 8 条判据口径要不要写进注入规则（R11–R18）？"

syn_with_qc = dict(base) # 有「请裁」
syn_with_qc["id"] = "TSK-DEC-SYN-0467"
syn_with_qc["title"] = "【规则注入·请裁】今晚 8 条判据口径（R11–R18）是否写入 config/rules/ag-rules.md？"

# 验证除标题外全同
diff = [k for k in syn_no_qc if k != "title" and syn_no_qc.get(k) != syn_with_qc.get(k)]
print(f"  合成行除标题外差异字段: {diff if diff else '无（✅ 全同）'}")

res_syn_no = appt.is_board_worthy(syn_no_qc)
res_syn_yes = appt.is_board_worthy(syn_with_qc)
print(f"  合成行 无「请裁」  is_board_worthy = {res_syn_no}")
print(f"  合成行 有「请裁」  is_board_worthy = {res_syn_yes}")
print()

# 诊断
for label, r in [("无请裁", syn_no_qc), ("有请裁", syn_with_qc)]:
    print(f"  [{label}] is_test_noise={appt.is_test_noise(r)} "
          f"_is_dec_pending_row={appt._is_dec_pending_row(r)} "
          f"trig∈SET={str(r.get('trigger_category','')) in appt.PRESIDENT_TRIGGER_CATEGORIES}")

print()

# ── 7. 判据 ──
print("=" * 60)
print("判据")
print("=" * 60)
# AC1 核心：同一张卡（除标题外全同）、pending 状态、只改标题，结论是否翻转
if res_syn_no is False and res_syn_yes is True:
    print("🔴 BUG 存在：标题决定可见性（pending 下无「请裁」→False，有「请裁」→True）")
    print("   病灶：is_board_worthy 的标题子串过滤在 _is_dec_pending_row 之前/未生效")
    print("   ⇒ AC1 复现成立，本脚本红（bug 未修）")
    sys.exit(1)
elif res_syn_no is True and res_syn_yes is True:
    print("🟢 BUG 已修：pending 下两行都 True（标题不再决定可见性）")
    print("   兜底路径：trigger_category=UNCLASSIFIED_RULING_REQUEST ∈ PRESIDENT_TRIGGER_CATEGORIES")
    print("   或 _is_dec_pending_row（status=pending + category=DEC）")
    print("   ⇒ AC1 复现不成立（bug 已修）")
    print("   历史病灶：0507 记录时（2026-11-24）_is_dec_pending_row 尚未加入，标题子串过滤是唯一路径")
    sys.exit(0)
else:
    print(f"⚠️ 意外结果：无请裁={res_syn_no} 有请裁={res_syn_yes}（非预期组合，需人工核对）")
    sys.exit(2)
