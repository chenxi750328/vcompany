#!/usr/bin/env python3
"""归档并消费 .vp-brain-wake — 大脑/互搏 done 必须走此脚本，禁止手改 JSON。"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

VC = Path(__file__).resolve().parents[1]
WAKE = VC / ".vp-brain-wake"
DONE = VC / "data" / ".vp-brain-wake.done.jsonl"


def load_wake() -> dict | None:
    if not WAKE.is_file():
        return None
    try:
        return json.loads(WAKE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def archive(wake: dict) -> None:
    DONE.parent.mkdir(parents=True, exist_ok=True)
    with DONE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(wake, ensure_ascii=False) + "\n")
    WAKE.unlink(missing_ok=True)


def consume(*, note: str = "", debate_id: str | None = None, force: bool = False) -> int:
    wake = load_wake()
    if not wake:
        print("noop no wake file")
        return 0
    cur = wake.get("cursor") or {}
    if cur.get("consumed"):
        WAKE.unlink(missing_ok=True)
        print("noop already consumed")
        return 0
    did = (wake.get("debate") or {}).get("id")
    if debate_id and did and did != debate_id and not force:
        print(f"FAIL wake debate={did} != {debate_id} (use --force)", file=sys.stderr)
        return 1
    wake.setdefault("cursor", {})
    wake["cursor"]["consumed"] = True
    wake["cursor"]["consumed_at"] = datetime.now().astimezone().isoformat()
    if note:
        wake["cursor"]["consume_note"] = note
    archive(wake)
    print(f"consumed debate={did or '-'} note={note[:80]}")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="Consume VP brain wake")
    p.add_argument("--note", default="")
    p.add_argument("--debate-id", default="")
    p.add_argument("--force", action="store_true")
    args = p.parse_args()
    return consume(
        note=args.note,
        debate_id=args.debate_id or None,
        force=args.force,
    )


if __name__ == "__main__":
    raise SystemExit(main())
