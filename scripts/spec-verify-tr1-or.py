#!/usr/bin/env python3
"""校验 tr1-or-list.json：必填 OR + 九项模版字段。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

p = Path(__file__).resolve().parents[1] / "data" / "tr1-or-list.json"
REQUIRED_IDS = {
    "OR-VC-001",
    "OR-TB-001",
    "OR-DFX-001",
    "OR-EVOL-001",
    "OR-SPEC-001",
    "OR-HMI-001",
}
FIELDS = (
    "title",
    "description",
    "value",
    "customerAndScenarios",
    "acceptanceCases",
    "specConstraints",
    "submittedBy",
    "submittedAt",
    "dueAt",
)


def main() -> int:
    data = json.loads(p.read_text(encoding="utf-8"))
    ors = data.get("ors") or []
    found = {o["orId"] for o in ors if o.get("orId")}
    missing = REQUIRED_IDS - found
    if missing:
        print("FAIL missing ORs:", sorted(missing))
        return 1
    errs: list[str] = []
    for o in ors:
        oid = o.get("orId", "?")
        for f in FIELDS:
            v = o.get(f)
            if v is None or v == "" or v == []:
                errs.append(f"{oid}: missing or empty `{f}`")
        if o.get("acceptanceCases") and not isinstance(o["acceptanceCases"], list):
            errs.append(f"{oid}: acceptanceCases must be list")
        if o.get("specConstraints") and not isinstance(o["specConstraints"], list):
            errs.append(f"{oid}: specConstraints must be list")
    if errs:
        print("FAIL OR schema:")
        for e in errs:
            print(" ", e)
        return 1
    print("PASS tr1-or-list", len(ors), "ors · nine-field template OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
