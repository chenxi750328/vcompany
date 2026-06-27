from __future__ import annotations

from l5_route_selector import select_profile, task_requires


class TestTaskRequires:
    def test_turn_maps_to_meeting_profile(self):
        req = task_requires({"taskType": "turn"})
        assert req["profile"] == "meeting"

    def test_explicit_requires_preserved(self):
        req = task_requires({"requires": {"profile": "deep", "model": "opus"}})
        assert req["profile"] == "deep"
        assert req["model"] == "opus"

    def test_routine_default(self):
        req = task_requires({"taskType": "routine"})
        assert req["profile"] == "routine"


class TestSelectProfile:
    def test_meeting_profile_chain(self):
        sel = select_profile({"taskType": "turn"}, member_id="ag-chenfangsi")
        assert sel["profileId"] == "meeting"
        assert "ide-primary" in sel["chain"]

    def test_deep_profile_opus(self):
        sel = select_profile({"taskType": "deep_review"}, member_id="ag-chenfangzhu")
        assert sel["profileId"] == "deep"
        assert sel["model"] == "opus"
        assert sel["onlyVia"] == "ide-gui"

    def test_routine_profile_headless(self):
        sel = select_profile({"taskType": "routine"}, member_id="ag-chenfangsi")
        assert sel["profileId"] == "routine"
        assert sel["via"] == "headless"
