#!/usr/bin/env python3
"""AG-MEM index/search 机械门禁（G-MEM-02～03）。"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

VC = Path("/home/cx/vcompany")


def main() -> int:
    failed: list[str] = []
    for rel in (
        "scripts/ag-memory-index.py",
        "scripts/ag-memory-search.py",
        "scripts/ag_memory_index_lib.py",
        "data/runtime-capabilities.json",
        "docs/05-arch/AG-MEM机制设计_V1.md",
    ):
        if not (VC / rel).is_file():
            failed.append(f"missing {rel}")

    cap = json.loads((VC / "data/runtime-capabilities.json").read_text(encoding="utf-8"))
    mem = cap.get("memory") or {}
    if not mem.get("semanticSearch", {}).get("indexCli"):
        failed.append("capabilities.memory.semanticSearch.indexCli missing")

    r = subprocess.run(
        [sys.executable, str(VC / "scripts/ag-memory-index.py"), "--member", "human-vp", "--dry-run"],
        capture_output=True,
        text=True,
        cwd=str(VC),
        timeout=30,
    )
    if r.returncode != 0:
        failed.append(f"index dry-run exit {r.returncode}")

    idx = subprocess.run(
        [sys.executable, str(VC / "scripts/ag-memory-index.py"), "--member", "human-vp"],
        capture_output=True,
        text=True,
        cwd=str(VC),
        timeout=120,
    )
    if idx.returncode != 0:
        failed.append(f"index human-vp exit {idx.returncode}: {idx.stderr[:200]}")
    else:
        try:
            body = json.loads(idx.stdout)
            if not body.get("ok"):
                failed.append("index human-vp not ok")
        except json.JSONDecodeError:
            failed.append("index human-vp invalid json")

    sr = subprocess.run(
        [
            sys.executable,
            str(VC / "scripts/ag-memory-search.py"),
            "--member",
            "human-vp",
            "--query",
            "TR1 门径",
            "--top-k",
            "3",
        ],
        capture_output=True,
        text=True,
        cwd=str(VC),
        timeout=90,
    )
    if sr.returncode != 0:
        failed.append(f"search exit {sr.returncode}: {sr.stderr[:200]}")

    if failed:
        for f in failed:
            print(f"FAIL: {f}", file=sys.stderr)
        return 1

    print(json.dumps({"ok": True, "gate": "ag-memory-index-gate", "checks": 6}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
