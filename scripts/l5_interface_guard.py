#!/usr/bin/env python3
"""L5 接口护栏 — 对上 public 入口数 ≤ 4（详设 §2.3）。"""
from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

VC = Path("/home/cx/vcompany")
ADAPTER = VC / "scripts" / "l5_runtime_adapter.py"
WHITELIST = frozenset({"invoke", "capabilities", "outbox", "health"})


def _public_functions(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and not node.name.startswith("_"):
            out.add(node.name)
    return out


def main() -> int:
    if not ADAPTER.is_file():
        print(f"FAIL: missing {ADAPTER}", file=sys.stderr)
        return 1
    found = _public_functions(ADAPTER)
    extra = found - WHITELIST
    missing = WHITELIST - found
    failed: list[str] = []
    if extra:
        failed.append(f"extra public APIs: {sorted(extra)}")
    if missing:
        failed.append(f"missing whitelist APIs: {sorted(missing)}")
    if failed:
        for f in failed:
            print(f"FAIL: {f}", file=sys.stderr)
        return 1
    print(json.dumps({"ok": True, "gate": "l5-interface-guard", "apis": sorted(found)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    import json

    raise SystemExit(main())
