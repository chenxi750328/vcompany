#!/usr/bin/env python3
"""L5 AG-MEM · 语义检索 CLI。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from ag_memory_consolidate_lib import resolve_member_id  # noqa: E402
from ag_memory_index_lib import search_member  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="AG-MEM semantic search")
    ap.add_argument("--member", required=True)
    ap.add_argument("--query", required=True)
    ap.add_argument("--top-k", type=int, default=5)
    args = ap.parse_args()
    mid, _ = resolve_member_id(args.member)
    out = search_member(mid, args.query, top_k=args.top_k)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
