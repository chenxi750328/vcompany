from __future__ import annotations

from pathlib import Path

from ag_bridge_config_lib import bridge_config_path, load_bridge_config

VC = Path(__file__).resolve().parents[2]


class TestAgBridgeConfig:
    def test_canonical_config_exists(self):
        assert (VC / "data" / "ag-bridge-config.json").is_file()

    def test_bridge_config_path_prefers_canonical(self):
        assert bridge_config_path().name == "ag-bridge-config.json"

    def test_load_has_chenfangsi_channel(self):
        cfg = load_bridge_config()
        ch = (cfg.get("channels") or {}).get("chenfangsi") or {}
        assert ch.get("bridgeRoot") == "data/chenfangsi"
        assert ch.get("wakeSentinel") == "AGENT_LOOP_WAKE_chenfangsi"

    def test_load_bridge_config_empty_when_missing(self, monkeypatch, tmp_path):
        import ag_bridge_config_lib as cfg

        monkeypatch.setattr(cfg, "CANONICAL", tmp_path / "missing-canonical.json")
        monkeypatch.setattr(cfg, "LEGACY", tmp_path / "missing-legacy.json")
        assert load_bridge_config() == {"channels": {}}
