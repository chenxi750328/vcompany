"""B07 slice-integration · policy/runtime system tests (SYS-05/06/09, M0-TRY-*)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

VC = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(VC / "scripts"))


class TestSys05Policy:
    def test_policy_loads(self):
        pol = json.loads(
            (VC / "data/m0-vp-proxy-policy.json").read_text(encoding="utf-8")
        )
        assert pol["r1Ruling"]["scheme_B"] == "deprecated"


class TestSys06ChenzhengguRoute:
    def test_channel_config(self):
        cfg = json.loads(
            (VC / "data/president-channel-config.json").read_text(encoding="utf-8")
        )
        assert cfg["routes"]["ag-chenzhenggu"]["openclawAgentId"] == "chenzhenggu"


class TestSys09ExecGateDebt:
    """SYS-09 · 五模块 exec gate（honor WO outOfScope）"""

    def test_exec_gate(self):
        p = subprocess.run(
            [sys.executable, str(VC / "scripts/m0-test-exec-gate.py"), "--gate"],
            cwd=VC,
            capture_output=True,
            timeout=120,
        )
        assert p.returncode == 0, (p.stderr or p.stdout or b"")[:400]


class TestM0TryDep:
    def test_deploy_api_gate(self):
        p = subprocess.run(
            [
                sys.executable,
                str(VC / "scripts/m0-deploy-api-gate.py"),
                "--gate",
                "--base",
                "http://127.0.0.1:18766",
            ],
            cwd=VC,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert p.returncode == 0, (p.stdout or "") + (p.stderr or "")


class TestM0TryInt:
    def test_checkout_resolve_integration(self):
        p = subprocess.run(
            [
                sys.executable,
                str(VC / "scripts/m0-runtime-checkout-resolve.py"),
                "--role",
                "integration",
                "--json",
            ],
            cwd=VC,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert p.returncode == 0, p.stderr
        body = json.loads(p.stdout)
        for key in ("checkoutDir", "gitBranch", "dataRoot", "profilePath"):
            assert key in body and body[key]
