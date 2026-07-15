#!/usr/bin/env python3
"""peer outbox 命中辅助（供 wo-verify-command-lint 可选调用）。"""
from __future__ import annotations

import json
from pathlib import Path


def peer_outbox_hits(vc: Path, wo_id: str, member_id: str) -> list[str]:
    mid = member_id[3:] if member_id.startswith("ag-") else member_id
    outbox = vc / "data" / mid / "outbox"
    if not outbox.is_dir():
        return []
    hits: list[str] = []
    for fp in sorted(outbox.glob("*.json")):
        try:
            text = fp.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if wo_id and (wo_id in text or wo_id in fp.name):
            hits.append(str(fp.relative_to(vc)))
    return hits
