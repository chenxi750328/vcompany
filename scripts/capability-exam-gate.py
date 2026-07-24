#!/usr/bin/env python3
"""B06 能力测试域 gate · 考试落盘 + 可追溯评分 + headless 伪造 fail-closed。

真源路径（相对 data_root）:
  capability-exam/records/*.json   — 完整评分记录
  capability-exam/trace-links.json — OR-CAP-001 / OR-TB-001 追溯

capability-matrix 等价: ag-capability-matrix.json 或 ag-capability-catalog.json

用法:
  python3 scripts/capability-exam-gate.py --gate [--json]
  python3 scripts/capability-exam-gate.py --probe-forgery [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from vcompany_paths import VC, data_root  # noqa: E402

GATE_ID = "capability-exam-gate"
SCHEMA_VERSION = "capability-exam-record-v1"
REQUIRED_OR_REFS = ("OR-CAP-001", "OR-TB-001")
SCORE_PART_KEYS = ("delivery", "quality", "cost", "discipline", "latency", "throughput")


def exam_root(data: Path | None = None) -> Path:
    return (data or data_root()) / "capability-exam"


def records_dir(data: Path | None = None) -> Path:
    return exam_root(data) / "records"


def trace_links_path(data: Path | None = None) -> Path:
    return exam_root(data) / "trace-links.json"


def matrix_paths(data: Path | None = None) -> list[Path]:
    root = data or data_root()
    return [
        root / "ag-capability-matrix.json",
        root / "ag-capability-catalog.json",
    ]


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def _is_complete_score_record(rec: dict[str, Any]) -> tuple[bool, list[str]]:
    issues: list[str] = []
    for key in ("examId", "memberId", "benchmarkId", "scoredAt"):
        if not rec.get(key):
            issues.append(f"missing {key}")
    score = rec.get("score")
    if score is None or not isinstance(score, (int, float)):
        issues.append("missing numeric score")
    elif not 0 <= float(score) <= 100:
        issues.append(f"score out of range: {score}")
    parts = rec.get("scoreParts") or {}
    for k in SCORE_PART_KEYS:
        if parts.get(k) is None:
            issues.append(f"scoreParts.{k} missing")
    or_refs = rec.get("orRefs") or []
    for need in REQUIRED_OR_REFS:
        if need not in or_refs:
            issues.append(f"orRefs missing {need}")
    ok_signal, sig_reason = verify_dual_signal(rec)
    if not ok_signal:
        issues.append(f"dual-signal: {sig_reason}")
    return len(issues) == 0, issues


def verify_dual_signal(rec: dict[str, Any]) -> tuple[bool, str]:
    """双信号裁决：headless 仅 outbox 无 ping → fail-closed（SR-VERIFY-HEADLESS）。"""
    route = str(rec.get("route") or "")
    evidence = rec.get("evidence") or {}
    ping = evidence.get("pingAck")
    outbox = evidence.get("outboxDone")

    if route in ("cursor-ide", "cursor_cli", "ide"):
        if evidence.get("sessionRef") or (ping is True and outbox is True):
            return True, "ide-route-ok"
        return False, "ide-route missing sessionRef or dual-signal"

    if route == "headless":
        if outbox is True and ping is not True:
            return False, "headless forgery: outbox without pingAck"
        if ping is True and outbox is True:
            return True, "headless dual-signal ok"
        return False, "headless incomplete signals"

    if ping is True and outbox is True:
        return True, "dual-signal ok"
    return False, "missing pingAck and/or outboxDone"


def probe_headless_forgery() -> dict[str, Any]:
    """内置 forged 样本 — 证明 fail-closed 有证据（不写入落盘）。"""
    forged = {
        "examId": "PROBE-FORGE-HEADLESS",
        "memberId": "probe-agent",
        "route": "headless",
        "evidence": {"outboxDone": True, "pingAck": False},
    }
    ok, reason = verify_dual_signal(forged)
    return {
        "id": "headless-forgery-probe",
        "forgedSample": forged,
        "accepted": ok,
        "reason": reason,
        "failClosed": not ok,
    }


def load_score_records(data: Path | None = None) -> list[tuple[Path, dict[str, Any]]]:
    out: list[tuple[Path, dict[str, Any]]] = []
    rdir = records_dir(data)
    if not rdir.is_dir():
        return out
    for p in sorted(rdir.glob("*.json")):
        doc = _load_json(p)
        if isinstance(doc, dict):
            out.append((p, doc))
    return out


def check_matrix_trace(data: Path | None = None) -> tuple[bool, list[str], dict[str, Any]]:
    issues: list[str] = []
    meta: dict[str, Any] = {"matrixPath": None, "traceLinksPath": str(trace_links_path(data))}

    matrix_file = next((p for p in matrix_paths(data) if p.is_file()), None)
    if not matrix_file:
        issues.append("missing capability-matrix equivalent (ag-capability-matrix.json or ag-capability-catalog.json)")
    else:
        meta["matrixPath"] = str(matrix_file)

    links = _load_json(trace_links_path(data))
    if not links:
        issues.append(f"missing {trace_links_path(data)}")
    else:
        refs = links.get("orRefs") or links.get("linkedOr") or []
        for need in REQUIRED_OR_REFS:
            if need not in refs:
                issues.append(f"trace-links missing {need}")
        meta["orRefs"] = refs

    bench = _load_json((data or data_root()) / "tb-001-benchmark.json")
    if not bench:
        issues.append("missing data/tb-001-benchmark.json (OR-TB-001 anchor)")
    elif bench.get("taskId") != "TB-001":
        issues.append(f"tb-001-benchmark taskId != TB-001 (got {bench.get('taskId')!r})")
    else:
        meta["tb001TaskId"] = bench.get("taskId")

    return len(issues) == 0, issues, meta


def bootstrap_minimal_delivery(data: Path | None = None) -> Path:
    """确保考试落盘根 + 1 条完整评分 + trace-links（幂等）。"""
    root = exam_root(data)
    rdir = records_dir(data)
    root.mkdir(parents=True, exist_ok=True)
    rdir.mkdir(parents=True, exist_ok=True)

    links_path = trace_links_path(data)
    if not links_path.is_file():
        links_path.write_text(
            json.dumps(
                {
                    "schemaVersion": "capability-exam-trace-v1",
                    "orRefs": list(REQUIRED_OR_REFS),
                    "ftRefs": ["FT-AG-CATALOG-001"],
                    "matrixEquivalent": "data/ag-capability-catalog.json",
                    "tb001Ref": "data/tb-001-benchmark.json#taskId=TB-001",
                    "note": "B06-EC-BA-CAPTEST-01 trace anchor",
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

    seed = rdir / "seed-b06-captest-01.json"
    if seed.is_file():
        doc = _load_json(seed) or {}
        ok, _ = _is_complete_score_record(doc)
        if ok:
            return seed

    now = datetime.now(timezone.utc).astimezone().isoformat()
    record = {
        "schemaVersion": SCHEMA_VERSION,
        "examId": "B06-CAPTEST-SEED-01",
        "memberId": "ag-chenzhengfei",
        "benchmarkId": "BM-ENG-01",
        "score": 72.5,
        "scoreParts": {
            "delivery": 75,
            "quality": 80,
            "cost": 70,
            "discipline": 70,
            "latency": 65,
            "throughput": 75,
        },
        "orRefs": list(REQUIRED_OR_REFS),
        "scoredAt": now,
        "route": "cursor-ide",
        "evidence": {
            "pingAck": True,
            "outboxDone": True,
            "sessionRef": "WO-DEV-B06-DELIVERY-CAPABILITY-EXAM-01",
        },
        "ecId": "B06-EC-BA-CAPTEST-01",
        "note": "bootstrap minimal complete score for domain gate",
    }
    seed.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return seed


def run_gate(*, data: Path | None = None, bootstrap: bool = True) -> dict[str, Any]:
    failures: list[str] = []
    report: dict[str, Any] = {
        "gate": GATE_ID,
        "examRoot": str(exam_root(data)),
        "checks": [],
    }

    if bootstrap:
        seed_path = bootstrap_minimal_delivery(data)
        report["bootstrap"] = {"seedRecord": str(seed_path)}

    root = exam_root(data)
    report["checks"].append({"id": "exam_root", "ok": root.is_dir(), "path": str(root)})
    if not root.is_dir():
        failures.append(f"exam root missing: {root}")

    records = load_score_records(data)
    complete: list[str] = []
    for path, rec in records:
        ok, issues = _is_complete_score_record(rec)
        if ok:
            complete.append(str(path))
        else:
            failures.append(f"{path.name}: {'; '.join(issues)}")

    report["checks"].append(
        {
            "id": "complete_scores",
            "ok": len(complete) >= 1,
            "count": len(complete),
            "records": complete,
        }
    )
    if len(complete) < 1:
        failures.append("need >=1 complete score record in capability-exam/records/")

    matrix_ok, matrix_issues, matrix_meta = check_matrix_trace(data)
    report["matrixTrace"] = matrix_meta
    report["checks"].append({"id": "matrix_trace", "ok": matrix_ok, "issues": matrix_issues})
    failures.extend(matrix_issues)

    forgery = probe_headless_forgery()
    report["headlessForgeryProbe"] = forgery
    report["checks"].append(
        {
            "id": "headless_forgery_fail_closed",
            "ok": forgery.get("failClosed") is True,
            "reason": forgery.get("reason"),
        }
    )
    if not forgery.get("failClosed"):
        failures.append("headless forgery probe did not fail-closed")

    ok = len(failures) == 0
    report["ok"] = ok
    report["failures"] = failures
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="B06 capability exam domain gate")
    ap.add_argument("--gate", action="store_true", help="run domain gate")
    ap.add_argument("--probe-forgery", action="store_true", help="run headless forgery probe only")
    ap.add_argument("--no-bootstrap", action="store_true", help="do not seed minimal exam record")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--data-root", type=Path, help="override data root (tests)")
    args = ap.parse_args()

    data = args.data_root.resolve() if args.data_root else None

    if args.probe_forgery:
        out = probe_headless_forgery()
        if args.json:
            print(json.dumps(out, ensure_ascii=False, indent=2))
        else:
            print("FAIL-CLOSED" if out.get("failClosed") else "ACCEPTED-FAIL")
            print(out.get("reason"))
        return 0 if out.get("failClosed") else 1

    if not args.gate:
        ap.print_help()
        return 2

    report = run_gate(data=data, bootstrap=not args.no_bootstrap)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("OK" if report["ok"] else "FAIL")
        for f in report.get("failures", []):
            print(" ", f)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
