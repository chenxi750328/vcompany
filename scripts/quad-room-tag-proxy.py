#!/usr/bin/env python3
"""一次性：为历史 quad-room broadcast 行补 sentBy（默认 dry-run）。"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

VC = Path("/home/cx/vcompany")
ROOM = VC / "data" / ".quad-sync-room.jsonl"
_PROBE_RE = re.compile(r"(探针|测试·自动|响应探针|进度条探针|集成探针|【测试】|【探针】)")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--apply", action="store_true")
    args = p.parse_args()
    if not ROOM.is_file():
        print("no room log")
        return 0
    rows = []
    changed = 0
    for line in ROOM.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        if row.get("kind") == "broadcast" and not row.get("sentBy") and _PROBE_RE.search(str(row.get("text") or "")):
            row["sentBy"] = "inferred-proxy"
            row["proxySent"] = True
            row["proxyLabel"] = "疑似 Agent 代发（历史·已标注）"
            changed += 1
        rows.append(row)
    print(f"would tag {changed} broadcast rows")
    if args.apply and changed:
        ROOM.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
        print("applied")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
