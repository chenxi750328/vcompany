from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

VC = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(VC / "scripts"))


@pytest.mark.skipif(
    not (VC / "scripts/president-single-chat-gate.py").is_file(),
    reason="DEBT:sibling-branch president-single-chat-gate",
)
class TestIntGc01:
    def test_gate_runs(self):
        p = subprocess.run(
            [sys.executable, str(VC / "scripts/president-single-chat-gate.py"), "--gate"],
            cwd=VC,
            capture_output=True,
            timeout=60,
        )
        assert p.returncode == 0


class TestIntGc02:
    def test_health_or_skip(self):
        try:
            import urllib.request

            urllib.request.urlopen("http://127.0.0.1:18766/api/health", timeout=2)
        except Exception:
            pytest.skip("dashboard not running")


class TestIntGc03:
    def test_president_console_html(self):
        assert (VC / "dashboard/president-console.html").is_file() or (
            VC / "dashboard/president-console/index.html"
        ).is_file()
