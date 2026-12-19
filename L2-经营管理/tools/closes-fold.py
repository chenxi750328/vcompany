#!/usr/bin/env python3
"""closes.jsonl 的 test 行排除 / 折叠 / 三数复算（TSK-DEL-0454）。

口径（唯一）：
  * `test: true` 的行是测试数据，读取/折叠路径必须排除；
  * 同一行同时出现 test=true 与 test=false（含重复键、list/dict 混合值）⇒ 硬报错，
    不静默取一个；
  * 审计折叠死口径（VP 2026-11-23 12:51）：折叠键 = `(doc, str(seq))`，按文件顺序取该键最后一条；
    不做 int/str 之外任何归并；然后筛“含克劳”。先折叠再筛、先去 test 再折叠都得 1。
  * 页面/门禁现有 canonical 键是 `target ?? seq`，本工具的审计折叠不复用它（target 有 int/str 混用）。

统计（AC3）：
  克劳真实行     = test 不为 true 且 verified_by_ag == 陈克劳 的行数（30）
  克劳测试行     = test 为 true   且 verified_by_ag == 陈克劳 的行数（21）
  折叠后真实行   = 按 (doc,str(seq)) 折叠、去 test、筛含克劳的行数（1）
  含克劳总行     = 30 + 21 = 51
  折叠后含克劳   = 按 (doc,str(seq)) 折叠（含 test）后筛含克劳的行数（22）

用法：
  python3 tools/closes-fold.py                 # 文本三数 + 对照数
  python3 tools/closes-fold.py --json          # 机读
  python3 tools/closes-fold.py --assert-expected # 30/21/1 不等则退出 1
  python3 tools/closes-fold.py --fold          # 输出逐 seq 折叠结果（JSON）
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

DEFAULT_CLOSES = Path(__file__).resolve().parents[1] / "reviews-site" / "data" / "closes.jsonl"
SIGNER = "陈克劳"
TRUE_STR = {"true", "1", "yes", "y"}
FALSE_STR = {"false", "0", "no", "n", ""}


class TestFlagConflict(Exception):
    """同一行同时声明 test=true 与 test=false，或 test 值非法。"""


def _pairs_hook(pairs):
    seen = {}
    for k, v in pairs:
        if k in seen:
            raise TestFlagConflict(f"duplicate JSON key {k!r} in one row")
        seen[k] = v
    return seen


def load_rows(path: Path) -> list[dict]:
    rows = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            r = json.loads(line, object_pairs_hook=_pairs_hook)
        except TestFlagConflict:
            raise
        except Exception as e:
            raise TestFlagConflict(f"line {i}: invalid JSON: {e}") from e
        # 行号只用于报错，不进入业务字段
        r["__line__"] = i
        rows.append(r)
    return rows


def _one_flag(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, int) and v in (0, 1):
        return bool(v)
    if isinstance(v, str):
        s = v.strip().lower()
        if s in TRUE_STR:
            return True
        if s in FALSE_STR:
            return False
    raise TestFlagConflict(f"invalid test value: {v!r}")


def test_flag(row: dict) -> bool:
    """严格解析 test；同时 true/false ⇒ TestFlagConflict。"""
    if "test" not in row:
        return False
    v = row["test"]
    if isinstance(v, (list, tuple, set)):
        vals = {_one_flag(x) for x in v}
        if len(vals) > 1:
            raise TestFlagConflict(f"line {row.get('__line__')}: test 同时 true/false: {v!r}")
        return vals.pop() if vals else False
    if isinstance(v, dict):
        vals = {_one_flag(x) for x in v.values()}
        if len(vals) > 1:
            raise TestFlagConflict(f"line {row.get('__line__')}: test 同时 true/false: {v!r}")
        return vals.pop() if vals else False
    return _one_flag(v)


def is_test(row: dict) -> bool:
    return test_flag(row)


def fold_key(row: dict):
    """审计死口径：折叠键 = (doc, str(seq))；不是 target??seq。"""
    seq = row.get("seq")
    if seq is None:
        return None
    return (str(row.get("doc") or ""), str(seq))


def fold_rows(rows: list[dict], include_test: bool = False) -> dict:
    """按 (doc,str(seq)) 取文件顺序最后一条；默认排除 test（读侧口径）。"""
    last = {}
    for r in rows:
        if not include_test and is_test(r):
            continue
        k = fold_key(r)
        if k is not None:
            last[k] = r
    return last


def stats(rows: list[dict]) -> dict:
    real = [r for r in rows if not is_test(r) and r.get("verified_by_ag") == SIGNER]
    test = [r for r in rows if is_test(r) and r.get("verified_by_ag") == SIGNER]
    # AC3 死口径：先折叠 (doc,str(seq))，再筛含克劳；去 test 后折叠 = 1
    folded_real = sum(1 for r in fold_rows(rows).values()
                      if SIGNER in str(r.get("verified_by_ag")))
    # 对照：含 test 折叠后含克劳 = 22
    folded_all_kelao = sum(1 for r in fold_rows(rows, include_test=True).values()
                           if SIGNER in str(r.get("verified_by_ag")))
    return {
        "total_rows": len(rows),
        "kelao_real_rows": len(real),
        "kelao_test_rows": len(test),
        "kelao_total_rows": len(real) + len(test),
        "folded_real_rows": folded_real,
        "folded_kelao_rows": folded_all_kelao,
        "test_rows": sum(1 for r in rows if is_test(r)),
    }


def main() -> int:
    ap = _UP(description="closes.jsonl test 排除/折叠/三数复算")
    ap.add_argument("--closes", default=os.environ.get("CLOSES_FILE", str(DEFAULT_CLOSES)))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--fold", action="store_true")
    ap.add_argument("--assert-expected", action="store_true")
    args = ap.parse_args()
    try:
        rows = load_rows(Path(args.closes))
        if args.fold:
            folded = fold_rows(rows)
            print(json.dumps(folded, ensure_ascii=False, indent=1, default=str))
            return 0
        s = stats(rows)
    except TestFlagConflict as e:
        print(f"FAIL test flag conflict: {e}", file=sys.stderr)
        return 2
    expected = {"kelao_real_rows": 30, "kelao_test_rows": 21, "folded_real_rows": 1,
                "kelao_total_rows": 51}
    ok = all(s[k] == v for k, v in expected.items())
    if args.json:
        print(json.dumps(s, ensure_ascii=False, sort_keys=True))
    else:
        print(f"克劳真实行={s['kelao_real_rows']}")
        print(f"克劳测试行={s['kelao_test_rows']}")
        print(f"折叠后真实行={s['folded_real_rows']}")
        print(f"含克劳总行={s['kelao_total_rows']}")
        print(f"折叠后含克劳={s['folded_kelao_rows']}（对照，不参与三数断言）")
        print(f"[对照] test行={s['test_rows']}；总行={s['total_rows']}")
        print(f"{'PASS' if ok else 'FAIL'} 三数复算 期望 30/21/1（含克劳总行 51）")
    if args.assert_expected and not ok:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
