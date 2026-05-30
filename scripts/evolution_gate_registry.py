#!/usr/bin/env python3
"""IPD 门禁 id 真源：data/spec-registry.json · ipdGateIds。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "data/spec-registry.json"


def load_registry() -> dict:
    if not REGISTRY.is_file():
        return {}
    return json.loads(REGISTRY.read_text(encoding="utf-8"))


def load_ipd_gates() -> list[dict]:
    return list(load_registry().get("ipdGateIds") or [])


def gate_id_set() -> frozenset[str]:
    return frozenset(g.get("gateId") for g in load_ipd_gates() if g.get("gateId"))


def validate_held_until(value: str) -> None:
    if not value or not isinstance(value, str):
        raise ValueError("held_until must be non-empty string")
    allowed = gate_id_set()
    if value not in allowed:
        known = ", ".join(sorted(allowed))
        raise ValueError(
            f"held_until={value!r} not in spec-registry ipdGateIds; known: {known}"
        )


def gate_meta(gate_id: str) -> dict | None:
    for g in load_ipd_gates():
        if g.get("gateId") == gate_id:
            return g
    return None
