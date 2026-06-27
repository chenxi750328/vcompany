from __future__ import annotations

import sys
from pathlib import Path

VC = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(VC / "scripts"))

from quad_meeting_target_lib import (  # noqa: E402
    extract_respondent_ids,
    format_meeting_header,
    mention_aliases_for,
    resolve_respondents,
    strip_mention_tokens,
)


class TestMentionParse:
    def test_at_full_name(self):
        alias = mention_aliases_for(["ag-chenfangsi", "ag-chenfangzhu"], label_for=lambda m: {"ag-chenfangsi": "陈方思", "ag-chenfangzhu": "陈方柱"}[m])
        ids = extract_respondent_ids("@陈方思 请说明", alias)
        assert ids == ["ag-chenfangsi"]

    def test_at_short_and_member_id(self):
        alias = mention_aliases_for(["ag-chenfangsi", "ag-chenfangzhu"])
        assert extract_respondent_ids("@思 你好", alias) == ["ag-chenfangsi"]
        assert extract_respondent_ids("@ag-chenfangzhu 你好", alias) == ["ag-chenfangzhu"]

    def test_zhizhi(self):
        alias = mention_aliases_for(["ag-chenfangsi", "ag-chenfangzhu"])
        ids = extract_respondent_ids("【致：柱、思】请对齐", alias)
        assert ids == ["ag-chenfangzhu", "ag-chenfangsi"]

    def test_strip_tokens(self):
        assert strip_mention_tokens("@陈方思 正文") == "正文"

    def test_no_mention_fallback_all_attendees(self):
        display, targets, labels = resolve_respondents(
            "全员讨论",
            ["ag-chenfangsi", "ag-chenfangzhu"],
            label_for=lambda m: {"ag-chenfangsi": "陈方思", "ag-chenfangzhu": "陈方柱"}[m],
        )
        assert display == "全员讨论"
        assert targets == ["ag-chenfangsi", "ag-chenfangzhu"]
        assert labels == ["陈方思", "陈方柱"]

    def test_subset_respondents(self):
        display, targets, labels = resolve_respondents(
            "@柱 只问你",
            ["ag-chenfangsi", "ag-chenfangzhu"],
            label_for=lambda m: {"ag-chenfangsi": "陈方思", "ag-chenfangzhu": "陈方柱"}[m],
        )
        assert targets == ["ag-chenfangzhu"]
        assert labels == ["陈方柱"]
        assert "@" not in display

    def test_not_seated_raises(self):
        import pytest

        with pytest.raises(ValueError, match="respondent_not_seated"):
            resolve_respondents(
                "@思 你好",
                ["ag-chenfangzhu"],
                label_for=lambda m: "x",
            )


class TestMeetingHeader:
    def test_header_marks_respondents_and_audience(self):
        h = format_meeting_header(
            display_text="模块边界？",
            attendee_labels=["陈方思", "陈方柱"],
            respondent_labels=["陈方思"],
            wo_id="WO-X",
        )
        assert "陈方思（需回答）" in h
        assert "陈方柱（旁听）" in h
        assert "模块边界" in h
