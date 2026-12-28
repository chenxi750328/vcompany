#!/usr/bin/env python3
"""A15 负例夹具：同(index,session)>1行 ⇒ 应 problems 非空，但现状静默通过。

被测对象：task-intent.py:222 check_cases(row)
主病灶：L232 dict 覆盖（{int(c.get("index")): c for c in ...}）

VP 口径（chat-20261127-100904, turn 2242）：
  A15 同(index,session)>1行 ⇒ problems 非空（主病灶 L232 dict 覆盖）
  判據（第 169 条）：一条判據完整性 = 对象 + 输入 + 期望 + 反例
  VP 指令：先只落 A15 并证明「现状会静默通过」

运行：python3 tools/_test-check-cases-A15.py
期望输出：
  A15  [红] 现状静默通过：ok=True, problems 空（缺陷实证）
  A15c [过] 反例：同 index 不同 session ⇒ 应过
"""
import sys, json, importlib.util
spec = importlib.util.spec_from_file_location("task_intent", "/home/cx/dptest/tools/task-intent.py")
task_intent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(task_intent)
check_cases = task_intent.check_cases

def run(name, row):
    res = check_cases(row)
    print(f"\n{'='*60}")
    print(f"{name}")
    print(f"{'='*60}")
    print(f"  输入 cases_checked: {json.dumps(row.get('cases_checked'), ensure_ascii=False)}")
    print(f"  输出 ok={res['ok']}  code={res['code']}")
    print(f"  输出 problems={json.dumps(res['problems'], ensure_ascii=False)}")
    return res

# ── A15 主例：同(index,session) 出现 2 行，最后一行 ok=true ──
# 场景：第二席（sess-aaa）先核验 index=0 为 ok=false（发现缺陷），
#       然后同一席（sess-aaa）再次核验 index=0 为 ok=true（修复后重验）。
# 期望（修复后）：problems 非空（检测到同 index+session 重复行）
# 实际（现状）：  dict 覆盖，最后一行 ok=true 生效 ⇒ ok=True, problems 空（静默通过）
row_a15 = {
    "test_cases": ["case-0"],
    "cases_checked": [
        {"index": 0, "session": "sess-aaa", "ok": False, "evidence_ref": "e1", "at": "2026-11-27T10:00:00+08:00"},
        {"index": 0, "session": "sess-aaa", "ok": True,  "evidence_ref": "e2", "at": "2026-11-27T10:01:00+08:00"},
    ],
}
res_a15 = run("A15 主例：同(index=0, session=sess-aaa) ×2行，最后 ok=true", row_a15)
if res_a15["ok"] and not res_a15["problems"]:
    print("  → [红] 现状静默通过：dict 覆盖，重复 (index,session) 未检出 ⇒ 缺陷实证 ✓")
    a15_red = True
else:
    print(f"  → [绿] 检出了：{res_a15['problems']}")
    a15_red = False

# ── A15b 对照：同(index,session) ×2行，最后一行 ok=false ──
# 对照：如果最后一行是 ok=false，则 E_CASES_FAILED 会被检出（但不是因为重复，而是因为失败）
row_a15b = {
    "test_cases": ["case-0"],
    "cases_checked": [
        {"index": 0, "session": "sess-aaa", "ok": True,  "evidence_ref": "e1", "at": "2026-11-27T10:00:00+08:00"},
        {"index": 0, "session": "sess-aaa", "ok": False, "evidence_ref": "e2", "at": "2026-11-27T10:01:00+08:00"},
    ],
}
res_a15b = run("A15b 对照：同(index=0, session=sess-aaa) ×2行，最后 ok=false", row_a15b)
if not res_a15b["ok"]:
    print(f"  → [检出] 但检出原因是 E_CASES_FAILED（最后一行失败），不是重复检测")
else:
    print(f"  → [意外通过]")

# ── A15c 反例：同 index 不同 session ⇒ 应过 ──
row_a15c = {
    "test_cases": ["case-0"],
    "cases_checked": [
        {"index": 0, "session": "sess-aaa", "ok": True, "evidence_ref": "e1", "at": "2026-11-27T10:00:00+08:00"},
        {"index": 0, "session": "sess-bbb", "ok": True, "evidence_ref": "e2", "at": "2026-11-27T10:01:00+08:00"},
    ],
}
res_a15c = run("A15c 反例：同 index=0，不同 session（aaa vs bbb）", row_a15c)
if res_a15c["ok"]:
    print("  → [过] 反例通过：不同 session 不冲突 ⇒ 符合预期 ✓")
else:
    print(f"  → [红] 反例未过：{res_a15c['problems']}")

# ── 总结 ──
print(f"\n{'='*60}")
print("总结")
print(f"{'='*60}")
print(f"  A15  主例（同 index+session ×2，最后 ok=true）：{'[红] 静默通过（缺陷实证）' if a15_red else '[绿] 已检出'}")
print(f"  A15b 对照（同 index+session ×2，最后 ok=false）：{'[检出] 但原因是失败，非重复' if not res_a15b['ok'] else '[意外通过]'}")
print(f"  A15c 反例（同 index 不同 session）：{'[过]' if res_a15c['ok'] else '[红]'}")
if a15_red:
    print(f"\n  ★ 结论：现状 check_cases() 对同(index,session)重复行静默通过（当最后行 ok=true 时），")
    print(f"    主病灶 = L232 dict 覆盖（dict comprehension 按 index 键，同 key 后值覆盖前值）")
    print(f"    A15b 对照证明：检出失败 ≠ 检出重复（原因不同）")
    print(f"    修复方向：在 dict 构建前检测 (index,session) 重复，problems 追加 E_CASES_DUP_INDEX_SESSION")
print()
sys.exit(0 if a15_red else 1)
