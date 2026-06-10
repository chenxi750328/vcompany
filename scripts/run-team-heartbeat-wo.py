#!/usr/bin/env python3
"""WO-OPS-TEAM-HEARTBEAT DAG 执行器 — AR-COMP-EXECUTOR-001。

薄执行层：读 WO workflow.dag → 按 taskType 分派执行 → Checker 验收 → 写交付件。
成员列表来自 WO DAG，不硬编码。Checker 来自 TaskType Registry，不内嵌业务逻辑。
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

VC = Path(__file__).resolve().parents[1]
WO_ID = "WO-OPS-TEAM-HEARTBEAT"
WO_PATH = VC / "data" / "work-orders" / f"{WO_ID}.json"
DELIVERABLE = VC / "data" / "ops" / "team-heartbeat-daily.json"

if str(VC / "scripts") not in sys.path:
    sys.path.insert(0, str(VC / "scripts"))


def _now() -> str:
    return datetime.now().astimezone().isoformat()


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _build_evidence(run_result: dict) -> dict:
    """run_member_heartbeat 结果 → Checker evidence 格式。"""
    outbox = run_result.get("outbox") or {}
    if outbox:
        return {
            "status": outbox.get("status"),
            "output": outbox.get("output"),
            "route": outbox.get("route"),
            "startedAt": outbox.get("startedAt"),
            "finishedAt": outbox.get("finishedAt"),
        }
    return {
        "output": run_result.get("output") or (
            json.dumps(run_result.get("detail") or {}) if run_result.get("detail") else ""
        ),
        "exitCode": run_result.get("exitCode", 0 if run_result.get("ok") else 1),
    }


def _execute_node(node: dict, cfg: dict, registry: dict) -> list[dict]:
    """执行 DAG 一个节点：分派所有 members，Checker 验证。"""
    from ag_heartbeat_lib import run_member_heartbeat  # noqa: E402
    from task_type_checker import verify  # noqa: E402

    task_type = node["taskType"]
    results = []
    for mid in node.get("members") or []:
        run_result = run_member_heartbeat(mid, cfg)
        evidence = _build_evidence(run_result)
        check = verify(task_type, evidence, registry)
        results.append({
            "memberId": mid,
            "taskType": task_type,
            "nodeId": node["id"],
            "passed": check["passed"],
            "reason": check["reason"],
            "ts": _now(),
        })
    return results


def main() -> int:
    from ag_heartbeat_lib import load_config  # noqa: E402
    from task_type_checker import load_registry  # noqa: E402

    wo = _load(WO_PATH)
    if not wo:
        print(f"ERROR: WO not found: {WO_PATH}", file=sys.stderr)
        return 1

    dag = (wo.get("workflow") or {}).get("dag") or []
    if not dag:
        print("ERROR: workflow.dag empty — run WO-DEV-HEARTBEAT-WO-V1 first", file=sys.stderr)
        return 1

    cfg = load_config()
    registry = load_registry()

    wo["status"] = "in_progress"
    wo["traffic"] = "yellow"
    wo["updatedAt"] = _now()
    _save(WO_PATH, wo)

    all_results: list[dict] = []
    for node in dag:
        all_results.extend(_execute_node(node, cfg, registry))

    total = len(all_results)
    passed = sum(1 for r in all_results if r["passed"])
    stale = [r["memberId"] for r in all_results if not r["passed"]]

    deliverable = {
        "workOrderId": WO_ID,
        "date": datetime.now().astimezone().strftime("%Y-%m-%d"),
        "ts": _now(),
        "clockIn": {"total": total, "pass": passed, "fail": len(stale)},
        "stale": stale,
        "results": all_results,
    }
    _save(DELIVERABLE, deliverable)

    all_pass = len(stale) == 0
    wo["status"] = "done" if all_pass else "open"
    wo["traffic"] = "green" if all_pass else "red"
    wo["lastRunDate"] = deliverable["date"]
    wo["links"] = {**(wo.get("links") or {}), "deliverable": str(DELIVERABLE.relative_to(VC))}
    wo["updatedAt"] = _now()
    _save(WO_PATH, wo)

    print(json.dumps({
        "woStatus": wo["status"],
        "clockIn": deliverable["clockIn"],
        "stale": stale,
        "deliverable": str(DELIVERABLE),
    }, ensure_ascii=False, indent=2))
    return 0 if all_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
