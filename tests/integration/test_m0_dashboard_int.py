from __future__ import annotations

import json
import sys
from pathlib import Path

VC = Path(__file__).resolve().parents[2]


class TestIntDb01:
    def test_reviews_html(self):
        assert (VC / "dashboard/reviews.html").is_file()


class TestIntDb02:
    def test_team_members(self):
        data = json.loads((VC / "data/team-members.json").read_text(encoding="utf-8"))
        ids = {m["memberId"] for m in data.get("members") or []}
        assert "ag-llama-agent" in ids
        assert "ag-chenzhenggu" in ids


class TestIntDb03:
    def test_scheduler_snapshot_parseable(self):
        p = VC / "data/ops/scheduler-last-tick.json"
        if not p.is_file():
            return
        json.loads(p.read_text(encoding="utf-8"))
