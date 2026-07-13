#!/usr/bin/env python3
"""刷新全部 WO 的 releasePlan，并回写 C10 release plan workOrders[]。"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

from vcompany_paths import VC

from wo_release_plan_lib import (
    PLAN_PATH,
    aggregate_work_orders,
    apply_release_plan,
    infer_release_plan,
    lint_release_plan,
    load_release_plan,
)

WO_DIR = VC / "data/work-orders"
LINT_DIR = VC / "data/ops/wo-lint"
REPORT_PATH = LINT_DIR / "wo-release-plan-refresh-report.json"
LINT_SCRIPT = VC / "scripts/wo-verify-command-lint.py"


def _ts() -> str:
    tz = timezone(timedelta(hours=8))
    return datetime.now(tz).strftime("%Y-%m-%dT%H:%M:%S%z")


def refresh_all(*, write: bool, force: bool, relint: bool) -> dict:
    plan = load_release_plan()
    results: list[dict] = []
    lint_issues: dict[str, list[str]] = {}

    for fp in sorted(WO_DIR.glob("WO-*.json")):
        wo = json.loads(fp.read_text(encoding="utf-8"))
        wid = wo.get("id") or fp.stem
        before = wo.get("releasePlan")
        updated = apply_release_plan(wo, plan, force=force)
        after = updated.get("releasePlan")
        issues = lint_release_plan(updated, plan)
        lint_issues[wid] = issues

        changed = before != after
        if write and changed:
            updated["updatedAt"] = _ts()
            fp.write_text(
                json.dumps(updated, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

        entry = {
            "woId": wid,
            "changed": changed,
            "targetBuild": (after or {}).get("targetBuild"),
            "deliveryClass": (after or {}).get("deliveryClass"),
            "sliceId": (after or {}).get("sliceId"),
            "lintOk": not issues,
            "lintIssues": issues,
        }
        results.append(entry)

        if relint:
            LINT_DIR.mkdir(parents=True, exist_ok=True)
            lint_out = LINT_DIR / f"{wid}-lint.txt"
            proc = subprocess.run(
                [sys.executable, str(LINT_SCRIPT), "--wo", str(fp), "--gate"],
                capture_output=True,
                text=True,
                cwd=str(VC),
            )
            lint_out.write_text(
                proc.stdout + (proc.stderr or ""),
                encoding="utf-8",
            )
            entry["relintExit"] = proc.returncode

    if write:
        by_build = aggregate_work_orders(plan)
        for b in plan.get("builds") or []:
            vs = b.get("versionString")
            if vs:
                b["workOrders"] = by_build.get(str(vs), [])
        plan["updatedAt"] = datetime.now(timezone(timedelta(hours=8))).strftime(
            "%Y-%m-%d"
        )
        plan["workOrderRefreshAt"] = _ts()
        PLAN_PATH.write_text(
            json.dumps(plan, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    ok = all(not v for v in lint_issues.values())
    report = {
        "ok": ok,
        "ranAt": _ts(),
        "woCount": len(results),
        "changedCount": sum(1 for r in results if r["changed"]),
        "lintFailCount": sum(1 for r in results if not r["lintOk"]),
        "results": results,
        "planUpdated": write,
    }
    LINT_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="写回 WO 与 release plan")
    ap.add_argument("--force", action="store_true", help="强制覆盖已有 releasePlan")
    ap.add_argument("--relint", action="store_true", help="逐 WO 跑 wo-verify-command-lint")
    ap.add_argument("--dry-run", action="store_true", help="仅报告不写盘")
    args = ap.parse_args()
    write = args.write and not args.dry_run
    report = refresh_all(write=write, force=args.force or write, relint=args.relint)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
