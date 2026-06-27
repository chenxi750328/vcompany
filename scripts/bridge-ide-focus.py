#!/usr/bin/env python3
"""一行绑定 IDE 窗口到桥接通道（陈方思/陈方柱）。开窗后可选执行一次。"""
from __future__ import annotations

import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from bridge_wake_store import BRIDGE_CHANNELS, save_json_atomic  # noqa: E402

VC = Path("/home/cx/vcompany")
FOCUS = VC / "data" / ".bridge-ide-focus.json"


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] not in BRIDGE_CHANNELS:
        print(f"用法: {sys.argv[0]} <{'|'.join(BRIDGE_CHANNELS)}>")
        sys.exit(1)
    ch = sys.argv[1]
    from datetime import datetime

    save_json_atomic(
        FOCUS,
        {
            "channel": ch,
            "ts": datetime.now().astimezone().isoformat(),
            "source": "bridge-ide-focus.py",
        },
    )
    print(f"OK: IDE 焦点 → {ch}（hook 下次 sessionStart 将自动处理 processing/inbox）")


if __name__ == "__main__":
    main()
