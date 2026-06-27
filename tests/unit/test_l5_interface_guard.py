from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

VC = Path(__file__).resolve().parents[2]


class TestL5InterfaceGuard:
    def test_whitelist_only_four_apis(self):
        proc = subprocess.run(
            [sys.executable, str(VC / "scripts" / "l5_interface_guard.py")],
            capture_output=True,
            text=True,
            cwd=str(VC),
        )
        assert proc.returncode == 0, proc.stderr
        row = json.loads(proc.stdout.strip())
        assert row["ok"] is True
        assert set(row["apis"]) == {"capabilities", "health", "invoke", "outbox"}
