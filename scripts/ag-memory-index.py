#!/usr/bin/env python3
"""L5 AG-MEM · 叙事源索引 CLI。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from ag_memory_consolidate_lib import resolve_member_id  # noqa: E402
from ag_memory_index_lib import index_member  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="AG-MEM index (Ollama embed + sqlite)")
    ap.add_argument("--member", required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    mid, _ = resolve_member_id(args.member)
    out = index_member(mid, dry_run=args.dry_run)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
