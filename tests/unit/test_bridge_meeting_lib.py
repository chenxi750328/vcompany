from __future__ import annotations

import json

from bridge_meeting_lib import _outbox_ok, headless_failed, primary_ide_model


class TestHeadlessFailed:
    def test_usage_limit_is_failure(self):
        assert headless_failed("ActionRequiredError: usage limit", "done") is True

    def test_good_output_not_failure(self):
        assert headless_failed("meeting-chain-probe-OK", "done") is False

    def test_error_status_is_failure(self):
        assert headless_failed("ok text", "error") is True


class TestOutboxOk:
    def test_ide_route_required(self):
        assert _outbox_ok({"status": "done", "route": "cursor-ide-auto", "output": "x"}, require_ide_route=True)
        assert not _outbox_ok({"status": "done", "route": "headless:auto", "output": "x"}, require_ide_route=True)

    def test_outbox_is_ide_e2e(self):
        from bridge_meeting_lib import outbox_is_ide_e2e

        assert outbox_is_ide_e2e({"status": "done", "route": "cursor-ide-sonnet", "output": "OK"})
        assert not outbox_is_ide_e2e({"status": "done", "route": "headless:auto", "output": "OK"})

    def test_rejects_usage_limit_output(self):
        row = {"status": "done", "route": "cursor-ide", "output": "usage limit exceeded"}
        assert not _outbox_ok(row)


class TestPrimaryIdeModel:
    def test_chenfangsi_sonnet(self):
        assert primary_ide_model("ag-chenfangsi") == "claude-4.6-sonnet-medium-thinking"

    def test_chenfangzhu_opus(self):
        assert primary_ide_model("ag-chenfangzhu") == "opus"


class TestAssertE2eMeetingProbe:
    def test_rejects_cli_fallback(self):
        from bridge_meeting_lib import assert_e2e_meeting_probe

        ok, reason = assert_e2e_meeting_probe(
            {"ok": True, "route": "headless:auto", "chain": "cli-auto", "usedFallback": True},
            member_id="ag-chenfangsi",
            task_id="missing-task",
        )
        assert not ok
        assert "fallback" in reason.lower() or "cursor-ide" in reason

    def test_accepts_ide_route_on_disk(self, tmp_path, monkeypatch):
        from bridge_meeting_lib import assert_e2e_meeting_probe

        root = tmp_path / "chenfangsi"
        (root / "outbox").mkdir(parents=True)
        tid = "probe-ok"
        (root / "outbox" / f"{tid}.json").write_text(
            json.dumps({"status": "done", "route": "cursor-ide-auto", "output": "turn-invoke-probe-OK"}),
            encoding="utf-8",
        )

        def fake_root(member_id: str):
            return root if member_id == "ag-chenfangsi" else None

        import bridge_meeting_lib as bml

        monkeypatch.setattr(bml, "bridge_root_for_member", fake_root)
        ok, reason = assert_e2e_meeting_probe(
            {"ok": True, "route": "cursor-ide-auto", "chain": "ide-auto", "usedFallback": False},
            member_id="ag-chenfangsi",
            task_id=tid,
        )
        assert ok, reason
