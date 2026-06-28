from __future__ import annotations

import sys
from pathlib import Path

VC = Path(__file__).resolve().parents[1]
SCRIPTS = VC / "scripts"
TOOLS = VC / "tools" / "chenfangzhu"
for p in (str(SCRIPTS), str(TOOLS)):
    if p not in sys.path:
        sys.path.insert(0, p)
