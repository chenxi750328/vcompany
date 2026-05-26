#!/usr/bin/env python3
"""VP 小脑 — 读 .vp-stem-state，决定是否维持 .vp-brain-wake（本地规则，可选 Ollama）。"""
from __future__ import annotations

import json
import os
from pathlib import Path

VC = Path("/home/cx/vcompany")
STEM = VC / "data" / ".vp-stem-state"
WAKE = VC / ".vp-brain-wake"


def main() -> None:
    if not STEM.is_file():
        return
    stem = json.loads(STEM.read_text(encoding="utf-8"))
    reason = None
    if stem.get("plan_status") == "已批":
        reason = "plan_approved_continue"
    if stem.get("gateway") != "active":
        reason = "gateway_down_escalate"
    if reason:
        WAKE.write_text(
            json.dumps({"reason": reason, "stem": stem}, ensure_ascii=False),
            encoding="utf-8",
        )
    elif WAKE.is_file() and stem.get("plan_status") != "已批":
        WAKE.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
