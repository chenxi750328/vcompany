#!/usr/bin/env python3
"""手动兜底：正常开窗由 sessionStart hook 自动拉起，此脚本仅调试用。"""
from __future__ import annotations

import sys
from pathlib import Path

VC = Path("/home/cx/vcompany")
_SCRIPTS = VC / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from bridge_daemon_lib import ensure_bridge_stack  # noqa: E402


def main() -> None:
    if len(sys.argv) < 2:
        print("用法: bridge-ide-start.py <chenfangsi|chenfangzhu>  （调试用；正常无需执行）")
        sys.exit(1)
    info = ensure_bridge_stack(sys.argv[1])
    print(json.dumps(info, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    import json

    main()
