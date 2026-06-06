#!/usr/bin/env python3
"""总裁控制台 · 事件与订单管理（持久化到 JSONL + 内存）。"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

VC = Path("/home/cx/vcompany")
EVENTS_LOG = VC / "data" / ".president-events.jsonl"
ORDERS_LOG = VC / "data" / ".president-orders.jsonl"
TZ = timezone.utc  # noqa: F811 isort: skip


def _load_lines(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    out: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def list_events(limit: int = 100) -> list[dict]:
    events = _load_lines(EVENTS_LOG)
    events.sort(key=lambda e: e.get("ts", ""), reverse=True)
    return events[:limit]


def list_orders() -> list[dict]:
    orders = _load_lines(ORDERS_LOG)
    orders.sort(key=lambda e: e.get("ts", ""), reverse=True)
    return orders


def president_submit(target_agent_id: str, message: str, channel: str | None = None) -> dict:
    """记录/派发总裁指令到目标 agent，写入事件日志。"""
    now = datetime.now(TZ).astimezone().isoformat()
    event = {
        "ts": now,
        "kind": "president_order",
        "targetAgentId": target_agent_id,
        "channel": channel or "cursor_openclaw",
        "message": message[:500],
        "status": "submitted",
    }
    order = {**event, "kind": "order"}

    EVENTS_LOG.parent.mkdir(parents=True, exist_ok=True)
    ORDERS_LOG.parent.mkdir(parents=True, exist_ok=True)

    with EVENTS_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")
    with ORDERS_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(order, ensure_ascii=False) + "\n")

    return {"ok": True, "event": event}


# ── Journal helpers (used by president_todos_lib) ──────────────────────────

LOG = VC / "data" / ".president-journal.jsonl"
LOG.parent.mkdir(parents=True, exist_ok=True)


def _now_iso() -> str:
    return datetime.now(TZ).astimezone().isoformat()


def _append(data: dict) -> None:
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(data, ensure_ascii=False) + "\n")


def post_message(text: str, *, role: str = "", kind: str = "") -> None:
    _append({"ts": _now_iso(), "type": "message", "text": text, "role": role, "kind": kind})


def update_order(order_id: str, status: str, note: str = "") -> dict:
    orders = _load_lines(ORDERS_LOG)
    for o in orders:
        if o.get("orderId") == order_id:
            o["status"] = status
            o["note"] = note or o.get("note", "")
            o["updated"] = _now_iso()
            break
    ORDERS_LOG.write_text(
        "\n".join(json.dumps(o, ensure_ascii=False) for o in orders) + "\n",
        encoding="utf-8",
    )
    return {"ok": True, "orderId": order_id, "status": status}
