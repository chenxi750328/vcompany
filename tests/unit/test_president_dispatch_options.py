import json


class TestPresidentDispatchOptions:
    def test_chenfangsi_bridge_uses_ide_wake_from_ag_bridge_config(self):
        from president_dispatch_options_lib import dispatch_options_for_member

        opts = dispatch_options_for_member(
            "ag-chenfangsi",
            {"kind": "bridge_inbox", "bridgeRoot": "data/chenfangsi", "label": "陈方思"},
        )
        assert [b["id"] for b in opts["backends"]] == ["ide_wake"]
        assert opts["defaults"]["backendId"] == "ide_wake"
        model_ids = [m["id"] for m in opts["models"]]
        assert "claude-4.6-sonnet-medium-thinking" in model_ids
        assert opts["defaults"]["modelId"] == "claude-4.6-sonnet-medium-thinking"
        assert opts.get("bridgeSlug") == "chenfangsi"

    def test_chenfangzhu_bridge_default_opus(self):
        from president_dispatch_options_lib import dispatch_options_for_member

        opts = dispatch_options_for_member(
            "ag-chenfangzhu",
            {"kind": "bridge_inbox", "bridgeRoot": "data/chenfangzhu", "label": "陈方柱"},
        )
        assert [b["id"] for b in opts["backends"]] == ["ide_wake"]
        assert opts["defaults"]["modelId"] == "opus"

    def test_chenfangwu_bridge_gemini_ide(self):
        from president_dispatch_options_lib import dispatch_options_for_member

        opts = dispatch_options_for_member(
            "ag-chenfangwu",
            {"kind": "bridge_inbox", "bridgeRoot": "data/chenfangwu", "label": "陈方无"},
        )
        assert [b["id"] for b in opts["backends"]] == ["gemini_ide"]

    def test_human_vp_ide_keeps_ide_wake_backend(self):
        from president_dispatch_options_lib import dispatch_options_for_member

        opts = dispatch_options_for_member("human-vp-ide", {"kind": "cursor_wake"})
        assert "ide_wake" in [b["id"] for b in opts["backends"]]


class TestPresidentDispatchDataRoot:
    def test_dispatch_reads_profile_data_root_not_worktree(self, monkeypatch, tmp_path):
        data = tmp_path / "data"
        data.mkdir()
        (data / "president-channel-config.json").write_text(
            json.dumps(
                {
                    "routes": {
                        "ag-chenfangsi": {
                            "kind": "bridge_inbox",
                            "bridgeRoot": "data/chenfangsi",
                            "label": "陈方思",
                        }
                    }
                }
            ),
            encoding="utf-8",
        )
        (data / "ag-bridge-config.json").write_text(
            json.dumps(
                {
                    "channels": {
                        "chenfangsi": {
                            "ideType": "cursor-ide",
                            "label": "陈方思 · Cursor IDE 桥",
                            "meetingIdePrimaryModel": "claude-4.6-sonnet-medium-thinking",
                        }
                    }
                }
            ),
            encoding="utf-8",
        )
        monkeypatch.setenv("VCOMPANY_DATA_ROOT", str(data))
        from president_dispatch_options_lib import dispatch_options_for_member

        opts = dispatch_options_for_member(
            "ag-chenfangsi",
            {"kind": "bridge_inbox", "bridgeRoot": "data/chenfangsi"},
        )
        assert opts["defaults"]["backendId"] == "ide_wake"
