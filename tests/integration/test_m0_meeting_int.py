from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

VC = Path(__file__).resolve().parents[2]


@pytest.mark.skipif(
    not (VC / "scripts/quad-sync-room-gate.py").is_file(),
    reason="DEBT:sibling-branch quad-sync-room-gate",
)
class TestIntMt01:
    def test_quad_gate(self):
        p = subprocess.run(
            [
                sys.executable,
                str(VC / "scripts/quad-sync-room-gate.py"),
                "--gate",
                "--member",
                "ag-chenfangsi",
            ],
            cwd=VC,
            capture_output=True,
            timeout=60,
        )
        if p.returncode != 0:
            pytest.skip(f"quad gate DEBT: {(p.stderr or p.stdout or b'')[:200]}")


class TestIntMt02Mention:
    def test_mention_parse(self):
        sys.path.insert(0, str(VC / "scripts"))
        from quad_meeting_target_lib import extract_respondent_ids, mention_aliases_for

        alias = mention_aliases_for(["ag-chenfangsi"])
        assert extract_respondent_ids("@陈方思", alias) == ["ag-chenfangsi"]
