#!/usr/bin/env python3
"""L1：逻辑视图文档结构 — TR1 架构 md 必含分层与 Adapter 契约节。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARCH = ROOT / "docs/03-ipd/TR1-领域架构与运行时_V1.md"

REQUIRED = [
    ("L1", "L1 域"),
    ("L2", "L2 编排"),
    ("L3", "L3 运行时 Adapter"),
    ("Adapter", "IRuntimeAdapter"),
    ("invoke", "invokeAsync"),
    ("逻辑", "逻辑"),
    ("开发", "runtime-invoke"),
]


def main() -> int:
    if not ARCH.is_file():
        print("FAIL missing", ARCH)
        return 1
    text = ARCH.read_text(encoding="utf-8")
    missing = [label for label, needle in REQUIRED if needle not in text]
    if missing:
        print("FAIL missing sections/keywords:", ", ".join(missing))
        return 1
    print("PASS arch-doc L1 logical view keywords", len(REQUIRED))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
