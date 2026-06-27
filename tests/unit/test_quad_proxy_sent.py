from __future__ import annotations

import sys
from pathlib import Path

VC = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(VC / "scripts"))

from quad_sync_room_lib import infer_proxy_broadcast, resolve_sent_by_from_request, resolve_sent_meta  # noqa: E402


class TestResolveSentMeta:
    def test_president_console_not_proxy(self):
        m = resolve_sent_meta("president-console")
        assert m["proxySent"] is False
        assert m["sentBy"] == "president-console"

    def test_cursor_agent_proxy(self):
        m = resolve_sent_meta("cursor-agent")
        assert m["proxySent"] is True
        assert "Cursor" in m["proxyLabel"]

    def test_api_default_proxy(self):
        m = resolve_sent_meta(None)
        assert m["proxySent"] is True
        assert m["sentBy"] == "api"


class TestResolveSentByFromRequest:
    def test_body_president_console(self):
        assert resolve_sent_by_from_request({"sentBy": "president-console"}, {}) == "president-console"

    def test_referer_president_console(self):
        assert resolve_sent_by_from_request({}, {"Referer": "http://127.0.0.1:18766/dashboard/president-console.html"}) == "president-console"

    def test_missing_defaults_api(self):
        assert resolve_sent_by_from_request({}, {}) == "api"


class TestInferProxyBroadcast:
    def test_historical_probe_heuristic(self):
        inf = infer_proxy_broadcast({"kind": "broadcast", "text": "响应探针"})
        assert inf and inf.get("proxySent") is True

    def test_explicit_sent_by_skips_heuristic(self):
        assert infer_proxy_broadcast({"kind": "broadcast", "text": "响应探针", "sentBy": "president-console"}) is None
