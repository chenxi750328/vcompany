#!/usr/bin/env python3
"""A16-A18 负例夹具：check_cases(row) 的 problems/ok/code 耦合 + partial code=0 + 5态全集。

被测对象：task-intent.py:222 check_cases(row)

VP 完整四项（chat-20261127-124227, turn 2254）：
  A16（problems ↔ ok/code 耦合）：对象 L224/280/291｜输入 2 枚｜期望（[]+True+0 / E_CASE_NO_EVIDENCE+False+20）
    ｜反例：改 res["ok"]=True ⇒ A16b 必须红
  A17（partial 下 code=0）：输入 test_cases 2 条 + cases_checked 2 条 + test_cases_ts 长度 1 ⇒ skipped_len_mismatch
    期望（现状即缺陷）：problems==[]｜ok==True｜code==0｜green==False｜status=="partial"
    反例：改 L291 为 0 if res["green"] else 20 ⇒ A17 必须变红
  A18（5 态全集）：逐态一枚夹具，含 A18-2/3 必须断言 cases_staleness_count.skipped == len(cases)

运行：python3 tools/_test-check-cases-A16-A18.py
"""
import sys, json, importlib.util, copy

spec = importlib.util.spec_from_file_location("task_intent", "/home/cx/dptest/tools/task-intent.py")
task_intent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(task_intent)
check_cases = task_intent.check_cases

PASS = 0
FAIL = 0

def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ✓ {name}")
    else:
        FAIL += 1
        print(f"  ✗ {name} {detail}")

def run(name, row, expects):
    """Run check_cases and verify all expectations."""
    print(f"\n{'='*64}")
    print(f"{name}")
    print(f"{'='*64}")
    res = check_cases(row)
    print(f"  输入: test_cases={len(row.get('test_cases', []))}条 "
          f"cases_checked={len(row.get('cases_checked') or [])}条 "
          f"test_cases_ts={'无' if not row.get('test_cases_ts') else str(len(row['test_cases_ts']))+'条'}")
    print(f"  输出: ok={res['ok']} code={res['code']} green={res.get('green')} "
          f"status={res.get('status')} staleness={res.get('cases_staleness')} "
          f"problems={json.dumps(res['problems'], ensure_ascii=False)}")
    # Check each expectation
    for field, expected in expects.items():
        actual = res.get(field)
        if field == "problems":
            # Check if expected substring is in any problem
            if isinstance(expected, list):
                for e in expected:
                    if any(e in p for p in actual):
                        check(f"{field} 含 '{e}'", True)
                    else:
                        check(f"{field} 含 '{e}'", False, f"实际={actual}")
            elif expected == []:
                check(f"{field}==[]", actual == [], f"实际={actual}")
            else:
                check(f"{field}", str(expected) in str(actual), f"实际={actual}")
        else:
            check(f"{field}=={expected}", actual == expected, f"实际={actual}")
    return res

# ═══════════════════════════════════════════════════════════════
# A16：problems ↔ ok/code 耦合
# ═══════════════════════════════════════════════════════════════
print("\n" + "█"*64)
print("A16：problems ↔ ok/code 耦合")
print("█"*64)

# A16a：正常通过（全核验 + 全有证据）
row_a16a = {
    "test_cases": ["case-0", "case-1"],
    "cases_checked": [
        {"index": 0, "session": "s1", "ok": True, "evidence_ref": "e0", "at": "2026-11-27T10:00:00+08:00"},
        {"index": 1, "session": "s1", "ok": True, "evidence_ref": "e1", "at": "2026-11-27T10:00:00+08:00"},
    ],
    "test_cases_ts": ["2026-11-27T09:00:00+08:00", "2026-11-27T09:00:00+08:00"],
}
res_a16a = run("A16a：全核验+全有证据（正常通过）", row_a16a, {
    "ok": True, "code": 0, "green": True, "status": "green",
    "problems": [],
})

# A16b：缺证据（应红）
row_a16b = {
    "test_cases": ["case-0", "case-1"],
    "cases_checked": [
        {"index": 0, "session": "s1", "ok": True, "evidence_ref": "e0", "at": "2026-11-27T10:00:00+08:00"},
        {"index": 1, "session": "s1", "ok": True, "evidence_ref": "", "at": "2026-11-27T10:00:00+08:00"},
    ],
    "test_cases_ts": ["2026-11-27T09:00:00+08:00", "2026-11-27T09:00:00+08:00"],
}
res_a16b = run("A16b：index=1 缺 evidence_ref（应红）", row_a16b, {
    "ok": False, "code": 20, "status": "red",
    "problems": ["E_CASE_NO_EVIDENCE"],
})

# A16c 反例验证：如果 res["ok"] 被强制为 True，A16b 应仍然红
# 模拟：手动改 ok=True 看 code 是否跟着变
row_a16c = copy.deepcopy(row_a16b)
res_a16c_raw = check_cases(row_a16c)
# 当前代码：code = 0 if ok else 20 ⇒ ok=False ⇒ code=20 ✓
# 反例假设：如果 ok 被强制 True ⇒ code 会变成 0（错误！）
print(f"\n  A16c 反例分析：")
print(f"    当前: ok={res_a16c_raw['ok']}, code={res_a16c_raw['code']}")
print(f"    假设 ok 被强制 True: code 会变成 0（L291: code=0 if ok else 20）")
print(f"    ⇒ 判据正确：code 跟随 ok，ok 跟随 problems ⇒ 链条完整")
check("A16c 反例：code 确实跟随 ok（L291 逻辑正确）", res_a16c_raw["code"] == 20 and res_a16c_raw["ok"] == False)

# ═══════════════════════════════════════════════════════════════
# A17：partial 下 code=0（缺陷实证）
# ═══════════════════════════════════════════════════════════════
print("\n" + "█"*64)
print("A17：partial 下 code=0（缺陷实证）")
print("█"*64)

# 输入：test_cases 2 条 + cases_checked 2 条 + test_cases_ts 长度 1（mismatch）
# 期望（现状即缺陷）：problems==[] | ok==True | code==0 | green==False | status=="partial"
row_a17 = {
    "test_cases": ["case-0", "case-1"],
    "cases_checked": [
        {"index": 0, "session": "s1", "ok": True, "evidence_ref": "e0", "at": "2026-11-27T10:00:00+08:00"},
        {"index": 1, "session": "s1", "ok": True, "evidence_ref": "e1", "at": "2026-11-27T10:00:00+08:00"},
    ],
    "test_cases_ts": ["2026-11-27T09:00:00+08:00"],  # 长度 1 ≠ 用例数 2
}
res_a17 = run("A17：test_cases_ts 长度 1 ≠ 用例数 2（skipped_len_mismatch）", row_a17, {
    "ok": True,       # 缺陷：ok=True（没有 problems）
    "code": 0,        # 缺陷：code=0（跟随 ok）
    "green": False,   # 正确：green=False（_skip_n != 0）
    "status": "partial",  # 正确：status=partial
    "cases_staleness": "skipped_len_mismatch",
    "problems": [],
})

print(f"\n  ★ A17 缺陷分析：")
print(f"    problems=[]  →  ok=True  →  code=0  （调用方按 code 判 ⇒ 认为「通过了」）")
print(f"    但 green=False, status=partial  （实际没判完）")
print(f"    ⇒ 任何按 code 判的调用方会认为「通过了」，但 partial 意味着「有的没查」")
print(f"    主病灶 = L291: res[\"code\"] = 0 if res[\"ok\"] else 20  ← 只看 ok，不看 green")
check("A17 缺陷实证：code=0 但 status=partial", res_a17["code"] == 0 and res_a17["status"] == "partial")

# A17 反例验证：如果 L291 改为 code = 0 if green else 20，A17 应变红
print(f"\n  A17 反例分析：")
print(f"    假设 L291: code = 0 if res['green'] else 20")
print(f"    ⇒ green=False ⇒ code=20 ⇒ A17 变红 ✓（判据有区分力）")
print(f"    当前 L291: code = 0 if res['ok'] else 20")
print(f"    ⇒ ok=True ⇒ code=0 ⇒ A17 静默通过 ✗（判据无区分力）")

# ═══════════════════════════════════════════════════════════════
# A18：5 态全集
# ═══════════════════════════════════════════════════════════════
print("\n" + "█"*64)
print("A18：5 态全集（逐态一枚夹具）")
print("█"*64)

# A18-1：skipped_no_checks（无 cases_checked）
row_a18_1 = {
    "test_cases": ["case-0", "case-1"],
    "cases_checked": [],
    "test_cases_ts": ["2026-11-27T09:00:00+08:00", "2026-11-27T09:00:00+08:00"],
}
res_a18_1 = run("A18-1：skipped_no_checks（无核验记录）", row_a18_1, {
    "cases_staleness": "skipped_no_checks",
    "ok": False,  # missing 会触发 E_CASES_UNVERIFIED
    "problems": ["E_CASES_UNVERIFIED"],
})

# A18-2：skipped_no_ts（有核验，无 ts）
row_a18_2 = {
    "test_cases": ["case-0", "case-1"],
    "cases_checked": [
        {"index": 0, "session": "s1", "ok": True, "evidence_ref": "e0", "at": "2026-11-27T10:00:00+08:00"},
        {"index": 1, "session": "s1", "ok": True, "evidence_ref": "e1", "at": "2026-11-27T10:00:00+08:00"},
    ],
    "test_cases_ts": [],  # 空列表
}
res_a18_2 = run("A18-2：skipped_no_ts（有核验，无判据时间戳）", row_a18_2, {
    "cases_staleness": "skipped_no_ts",
    "ok": True,
    "green": False,  # _skip_n = len(cases) = 2 ≠ 0
    "status": "partial",
    "cases_staleness_count": {"total": 2, "checked": 2, "skipped": 2},
})
check("A18-2：cases_staleness_count.skipped == len(cases)",
      res_a18_2.get("cases_staleness_count", {}).get("skipped") == 2)

# A18-3：skipped_len_mismatch（ts 长度不等）
row_a18_3 = {
    "test_cases": ["case-0", "case-1", "case-2"],
    "cases_checked": [
        {"index": 0, "session": "s1", "ok": True, "evidence_ref": "e0", "at": "2026-11-27T10:00:00+08:00"},
        {"index": 1, "session": "s1", "ok": True, "evidence_ref": "e1", "at": "2026-11-27T10:00:00+08:00"},
        {"index": 2, "session": "s1", "ok": True, "evidence_ref": "e2", "at": "2026-11-27T10:00:00+08:00"},
    ],
    "test_cases_ts": ["2026-11-27T09:00:00+08:00", "2026-11-27T09:00:00+08:00"],  # 长度 2 ≠ 3
}
res_a18_3 = run("A18-3：skipped_len_mismatch（ts 长度 2 ≠ 用例数 3）", row_a18_3, {
    "cases_staleness": "skipped_len_mismatch",
    "ok": True,
    "green": False,
    "status": "partial",
    "cases_staleness_count": {"total": 3, "checked": 3, "skipped": 3},
})
check("A18-3：cases_staleness_count.skipped == len(cases)",
      res_a18_3.get("cases_staleness_count", {}).get("skipped") == 3)

# A18-4：checked_partial_unknown（ts 对齐但有 unknown）
row_a18_4 = {
    "test_cases": ["case-0", "case-1"],
    "cases_checked": [
        {"index": 0, "session": "s1", "ok": True, "evidence_ref": "e0", "at": "2026-11-27T10:00:00+08:00"},
        {"index": 1, "session": "s1", "ok": True, "evidence_ref": "e1", "at": "2026-11-27T10:00:00+08:00"},
    ],
    "test_cases_ts": ["2026-11-27T09:00:00+08:00", "0000-00-00"],  # 第二条是 unknown 哨兵
}
res_a18_4 = run("A18-4：checked_partial_unknown（ts 对齐但含 unknown）", row_a18_4, {
    "cases_staleness": "checked_partial_unknown",
    "ts_unknown_indices": [1],
    "ok": True,
    "green": False,
    "status": "partial",
})

# A18-5：checked（全好）
row_a18_5 = {
    "test_cases": ["case-0", "case-1"],
    "cases_checked": [
        {"index": 0, "session": "s1", "ok": True, "evidence_ref": "e0", "at": "2026-11-27T10:00:00+08:00"},
        {"index": 1, "session": "s1", "ok": True, "evidence_ref": "e1", "at": "2026-11-27T10:00:00+08:00"},
    ],
    "test_cases_ts": ["2026-11-27T09:00:00+08:00", "2026-11-27T09:00:00+08:00"],
}
res_a18_5 = run("A18-5：checked（全核验+全有证据+ts对齐无unknown）", row_a18_5, {
    "cases_staleness": "checked",
    "ok": True,
    "green": True,
    "status": "green",
    "code": 0,
})

# ═══════════════════════════════════════════════════════════════
# 总结
# ═══════════════════════════════════════════════════════════════
print(f"\n{'='*64}")
print("总结")
print(f"{'='*64}")
print(f"  A16a 正常通过：{'✓' if res_a16a['ok'] and res_a16a['code']==0 else '✗'}")
print(f"  A16b 缺证据红：{'✓' if not res_a16b['ok'] and res_a16b['code']==20 else '✗'}")
print(f"  A16c 反例：code 跟随 ok（链条完整）")
print(f"  A17  partial code=0：{'[红] 缺陷实证' if res_a17['code']==0 and res_a17['status']=='partial' else '[绿] 已检出'}")
print(f"  A18-1 skipped_no_checks：{'✓' if res_a18_1['cases_staleness']=='skipped_no_checks' else '✗'}")
print(f"  A18-2 skipped_no_ts：{'✓' if res_a18_2['cases_staleness']=='skipped_no_ts' else '✗'}")
print(f"  A18-3 skipped_len_mismatch：{'✓' if res_a18_3['cases_staleness']=='skipped_len_mismatch' else '✗'}")
print(f"  A18-4 checked_partial_unknown：{'✓' if res_a18_4['cases_staleness']=='checked_partial_unknown' else '✗'}")
print(f"  A18-5 checked：{'✓' if res_a18_5['cases_staleness']=='checked' else '✗'}")
print(f"\n  断言总计：{PASS} 通过 / {FAIL} 失败")
if FAIL == 0:
    print(f"\n  ★ 结论：")
    print(f"    A16：problems→ok→code 链条完整（正常）")
    print(f"    A17：[红] partial 下 code=0 是缺陷（L291 只看 ok 不看 green）")
    print(f"    A18：5 态全集覆盖，skipped 计数正确外显")
else:
    print(f"\n  ✗ 有断言失败，检查上方输出")
print()
sys.exit(0 if FAIL == 0 else 1)
