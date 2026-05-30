#!/usr/bin/env python3
"""L2：逻辑接口契约 — runtime-invoke schema 必含字段与架构 §2 冻结一致。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "data/schemas/runtime-invoke-v1.schema.json"
BASELINE = ROOT / "data/arch-contract-baseline.json"

# 架构 §2 冻结的 InvokeRequest 核心字段
INVOKE_FIELDS = {
    "agentId", "prompt", "business", "traceId",
    "attemptNumber", "maxAttempts", "mode", "timeoutMs", "taskName",
}
BUSINESS_FIELDS = {"projectId", "taskId", "stepId", "activityId", "beatId"}


def main() -> int:
    if not SCHEMA.is_file():
        print("FAIL missing schema")
        return 1
    sch = json.loads(SCHEMA.read_text(encoding="utf-8"))
    props = set((sch.get("properties") or {}).keys())
    missing = INVOKE_FIELDS - props
    biz = sch.get("properties", {}).get("business", {})
    biz_props = set((biz.get("properties") or {}).keys())
    biz_missing = {"projectId", "taskId"} - biz_props

    issues = []
    if missing:
        issues.append(f"schema missing top-level: {sorted(missing)}")
    if biz_missing:
        issues.append(f"schema business missing: {sorted(biz_missing)}")

    if BASELINE.is_file():
        base = json.loads(BASELINE.read_text(encoding="utf-8"))
        for k, v in base.get("invokeRequestFields", {}).items():
            if k not in props:
                issues.append(f"baseline expects field {k}")

    if issues:
        print("FAIL L2 contract drift:")
        for i in issues:
            print(" ", i)
        return 1
    print("PASS arch-contract L2 schema ↔ baseline")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
