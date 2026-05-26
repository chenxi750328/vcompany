#!/usr/bin/env python3
"""
Spec registry publish / plan / verify (TR1 design · M1 full run).

Usage:
  python3 scripts/spec-run.py plan [--release ID]
  python3 scripts/spec-run.py publish --release ID   # M1: write spec-releases/
  python3 scripts/spec-run.py verify [--release ID]
  python3 scripts/spec-run.py run --release ID       # M1: spawn via PO; TR1 dry-run only
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "data" / "spec-registry.json"
RELEASES_DIR = ROOT / "data" / "spec-releases"
RUNS_DIR = ROOT / "data" / "spec-runs"


def _load_registry() -> dict:
    return json.loads(REGISTRY.read_text(encoding="utf-8"))


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def cmd_publish(release_id: str) -> int:
    reg = _load_registry()
    RELEASES_DIR.mkdir(parents=True, exist_ok=True)
    files = []
    for doc in reg.get("specDocs", []):
        p = ROOT / doc["path"]
        if p.is_file():
            files.append({"path": doc["path"], "sha256": _sha256(p), "specDocId": doc["specDocId"]})
    out = {
        "releaseId": release_id,
        "publishedAt": datetime.now(timezone.utc).astimezone().isoformat(),
        "files": files,
        "specItems": reg.get("specItems", []),
    }
    out_path = RELEASES_DIR / f"{release_id}.json"
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"published {len(files)} spec docs -> {out_path}")
    return 0


def cmd_plan(release_id: str | None) -> int:
    reg = _load_registry()
    rid = release_id or f"draft-{datetime.now().strftime('%Y%m%d')}"
    items = []
    for it in reg.get("specItems", []):
        mode = it.get("autoRun", "spawn")
        items.append(
            {
                "checkId": it["checkId"],
                "agentId": it.get("defaultAgentId"),
                "mode": mode,
                "verifyScript": it.get("verifyScript"),
                "artifactPath": it.get("artifactPath"),
                "action": "verify_only" if mode == "verify_only" else "spawn_then_verify",
            }
        )
    plan = {
        "runId": f"plan-{rid}",
        "releaseId": rid,
        "taskId": f"SPEC-RUN-{rid}",
        "status": "planned",
        "note": "TR1: plan only; run/spawn requires PO approval and budget pool SPEC-RUN",
        "items": items,
    }
    print(json.dumps(plan, ensure_ascii=False, indent=2))
    return 0


def cmd_verify(release_id: str | None) -> int:
    reg = _load_registry()
    results = []
    for it in reg.get("specItems", []):
        script = it.get("verifyScript")
        if not script:
            results.append({"checkId": it["checkId"], "status": "skip", "reason": "no verifyScript"})
            continue
        sp = ROOT / script
        if not sp.is_file():
            results.append({"checkId": it["checkId"], "status": "fail", "reason": f"missing {script}"})
            continue
        # TR1: mark script present; full execution delegated to M1 / manual
        results.append({"checkId": it["checkId"], "status": "script_ok", "verifyScript": script})
    print(json.dumps({"releaseId": release_id, "results": results}, ensure_ascii=False, indent=2))
    return 1 if any(r.get("status") == "fail" for r in results) else 0


def main() -> int:
    p = argparse.ArgumentParser(description="vcompany spec registry runner (TR1)")
    sub = p.add_subparsers(dest="cmd", required=True)
    pub = sub.add_parser("publish", help="freeze spec doc hashes into spec-releases/")
    pub.add_argument("--release", required=True)
    pl = sub.add_parser("plan", help="print spawn/verify plan (no spawn)")
    pl.add_argument("--release", default=None)
    vf = sub.add_parser("verify", help="check verify scripts exist (TR1 lightweight)")
    vf.add_argument("--release", default=None)
    rn = sub.add_parser("run", help="execute spawns (M1; TR1 not enabled)")
    rn.add_argument("--release", required=True)
    args = p.parse_args()
    if args.cmd == "publish":
        return cmd_publish(args.release)
    if args.cmd == "plan":
        return cmd_plan(args.release)
    if args.cmd == "verify":
        return cmd_verify(args.release)
    if args.cmd == "run":
        print("TR1: `run` not enabled — use plan + manual spawn; see TR1-规范注册与执行落地_V1.md", file=sys.stderr)
        return 2
    return 1


if __name__ == "__main__":
    sys.exit(main())
