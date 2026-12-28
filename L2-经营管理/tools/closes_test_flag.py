"""closes.jsonl 的 test 行判定（共享小工具，TSK-DEL-0454）。

只做值解析，不做 JSON 解析；重复键的冲突由 tools/closes-fold.py 的
object_pairs_hook 负责，读取路径用本函数排除 test 行。
"""
from __future__ import annotations


class TestFlagConflict(ValueError):
    pass


def is_test_row(row: dict) -> bool:
    if "test" not in row:
        return False
    v = row["test"]
    if isinstance(v, bool):
        return v
    if isinstance(v, int) and v in (0, 1):
        return bool(v)
    if isinstance(v, str):
        s = v.strip().lower()
        if s in ("true", "1", "yes", "y"):
            return True
        if s in ("false", "0", "no", "n", ""):
            return False
    if isinstance(v, (list, tuple, set, dict)):
        vals = v.values() if isinstance(v, dict) else v
        flags = set()
        for x in vals:
            if isinstance(x, bool):
                flags.add(x)
            elif isinstance(x, int) and x in (0, 1):
                flags.add(bool(x))
            elif isinstance(x, str) and x.strip().lower() in ("true", "1", "yes", "y"):
                flags.add(True)
            elif isinstance(x, str) and x.strip().lower() in ("false", "0", "no", "n", ""):
                flags.add(False)
            else:
                raise TestFlagConflict(f"test 值非法: {v!r}")
        if len(flags) > 1:
            raise TestFlagConflict(f"同一行 test 同时 true/false: {v!r}")
        return flags.pop() if flags else False
    raise TestFlagConflict(f"test 值非法: {v!r}")
