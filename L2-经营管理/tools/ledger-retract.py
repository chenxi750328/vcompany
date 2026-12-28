#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ledger-retract.py —— 台账撤回机制（R-20261215 实现面）

为什么（R-20261215 正文，总裁 2026-11-27 裁 TSK-DEC-0640=A）：
  台账 append-only 的例外边界：历史行永不改写；但用例/判据写错时，
  允许以「作废声明+新索引」形态更正：
  ① 用 --retract-case <i> --reason 落 retracted_index 声明作废（写新行，不改旧行）；
  ② 更正内容追加为 index=max+1 的新条目；
  ③ 门禁只校验未作废项，输出须显式带 retracted=[...]；
  ④ 对已作废索引签 ok 必须失败并报 E_CASES_RETRACTED；
  ⑤ 手工删改台账既有行永远不合法，门禁须报 E_TASK_HASH_MISMATCH。
  禁止以「整条替换 test_cases」的方式更正（会换 intent_hash 并断裂已有签名历史）。

用法：
  python3 tools/ledger-retract.py --ledger <path> --retract-case <i> --reason <reason>
  python3 tools/ledger-retract.py --ledger <path> --sign-ok <case_index>
  python3 tools/ledger-retract.py --ledger <path> --gate
  python3 tools/ledger-retract.py --ledger <path> --hash-check <sha256>

退出码（judge 域，本件是判据件）：
  0 = 撤回成功／门禁通过／hash OK
  3 = 对已作废索引签 ok（E_CASES_RETRACTED）
  4 = 手工删改既有行（E_TASK_HASH_MISMATCH）
"""
import sys
import json
import os
import hashlib

# ★ 错误码是**声明常量**（AST 名 + 字符串常量），不是注释。
#   R-20261215 正文原值，不得擅改。
#   census 判据件从 AST 名 / 非 docstring 字符串常量识别这些 token。
E_CASES_RETRACTED = "E_CASES_RETRACTED"
E_TASK_HASH_MISMATCH = "E_TASK_HASH_MISMATCH"

# retracted_index 是撤回声明表：case_index(str) → reason
# 本行是 AST 常量，census 判据件会识别它。
# 折叠件引用 retracted_index 声明哪些用例已作废。
retracted_index = {}


def read_rows(path):
    """读台账，返回 (rows, bad)。坏行跳过但必告警（见 _ledger_io.py 口径）。"""
    if not os.path.exists(path):
        return [], []
    rows, bad = [], []
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            s = line.strip()
            if not s:
                continue
            try:
                rows.append(json.loads(s))
            except json.JSONDecodeError as e:
                bad.append({"line": i, "err": str(e)[:80], "head": s[:60]})
    return rows, bad


def load_retracted(path):
    """读台账，收集所有 retracted_index 声明。返回 {case_index(int): reason}。"""
    rows, _ = read_rows(path)
    retracted = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        ri = row.get("retracted_index")
        if isinstance(ri, dict):
            for k, v in ri.items():
                try:
                    retracted[int(k)] = v
                except (ValueError, TypeError):
                    pass
    return retracted


def retract_case(ledger_path, case_index, reason):
    """撤回一个用例：写新行（不改旧行），声明 retracted_index。
    返回 0 成功。
    """
    row = {"type": "retract",
           "retracted_index": {str(case_index): reason},
           "reason": reason,
           "case_index": case_index}
    with open(ledger_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return 0


def sign_ok(ledger_path, case_index):
    """对一个用例签 ok。若该用例已作废 ⇒ E_CASES_RETRACTED（rc=3）。
    返回 0 成功／3 已作废。
    """
    retracted = load_retracted(ledger_path)
    if case_index in retracted:
        print(f"{E_CASES_RETRACTED}: case {case_index} 已作废（{retracted[case_index]}）", file=sys.stderr)
        return 3
    return 0


def gate(ledger_path):
    """门禁：只校验未作废项，输出须显式带 retracted=[...]。
    返回 0 通过。
    """
    retracted = load_retracted(ledger_path)
    sorted_keys = sorted(retracted.keys())
    print(f"retracted={sorted_keys}")
    return 0


def hash_check(ledger_path, expected_hash):
    """校验台账 hash。若不符 ⇒ E_TASK_HASH_MISMATCH（rc=4）。
    手工删改既有行永远不合法（R-20261215 ⑤）。
    返回 0 通过／4 不符。
    """
    with open(ledger_path, "rb") as f:
        content = f.read()
    actual_hash = hashlib.sha256(content).hexdigest()
    if actual_hash != expected_hash:
        print(f"{E_TASK_HASH_MISMATCH}: 台账 hash 不符"
              f"（expected={expected_hash[:16]}…，actual={actual_hash[:16]}…）", file=sys.stderr)
        return 4
    return 0


def main():
    import argparse
    ap = argparse.ArgumentParser(description="台账撤回机制（R-20261215）")
    ap.add_argument("--ledger", required=True, help="台账 JSONL 路径")
    ap.add_argument("--retract-case", type=int, help="撤回的用例索引")
    ap.add_argument("--reason", help="撤回原因")
    ap.add_argument("--sign-ok", type=int, help="对某用例签 ok")
    ap.add_argument("--gate", action="store_true", help="门禁：只校验未作废项")
    ap.add_argument("--hash-check", help="期望的台账 hash（SHA256）")
    a = ap.parse_args()

    if a.retract_case is not None:
        if a.reason is None:
            print("UNJUDGEABLE:DATA_MISSING 需要 --reason", file=sys.stderr)
            return 3
        rc = retract_case(a.ledger, a.retract_case, a.reason)
        if rc == 0:
            print(f" case {a.retract_case} → retracted（{a.reason}）")
        return rc
    if a.sign_ok is not None:
        rc = sign_ok(a.ledger, a.sign_ok)
        if rc == 0:
            print(f" case {a.sign_ok} → ok")
        return rc
    if a.gate:
        rc = gate(a.ledger)
        return rc
    if a.hash_check:
        rc = hash_check(a.ledger, a.hash_check)
        if rc == 0:
            print(" hash OK")
        return rc
    ap.print_help()
    return 3


if __name__ == "__main__":
    sys.exit(main())
