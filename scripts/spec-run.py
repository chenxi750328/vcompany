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
VERIFY_POLICIES = frozenset({"defer_pdcp", "defer_m1", "not_applicable"})


def _load_registry() -> dict:
    return json.loads(REGISTRY.read_text(encoding="utf-8"))


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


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


def cmd_plan(release_id: str | None, out_path: Path | None = None) -> int:
    reg_bytes = REGISTRY.read_bytes()
    registry_sha256 = _sha256_bytes(reg_bytes)
    reg = json.loads(reg_bytes.decode("utf-8"))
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
    verify_results, verify_ok = verify_preflight(reg)
    plan = {
        "runId": f"plan-{rid}",
        "releaseId": rid,
        "taskId": f"SPEC-RUN-{rid}",
        "status": "planned" if verify_ok else "blocked",
        "generatedAt": datetime.now(timezone.utc).astimezone().isoformat(),
        "registryPath": "data/spec-registry.json",
        "registrySha256": registry_sha256,
        "itemCount": len(items),
        "verifyPreflightOk": verify_ok,
        "verifyPreflight": verify_results,
        "note": "TR1: plan only; run/spawn requires PO approval and budget pool SPEC-RUN",
        "items": items,
    }
    body = json.dumps(plan, ensure_ascii=False, indent=2) + "\n"
    plan["planSha256"] = _sha256_bytes(body.encode("utf-8"))
    text = json.dumps(plan, ensure_ascii=False, indent=2) + "\n"
    if out_path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text, encoding="utf-8")
        print(f"wrote {out_path}")
    print(text, end="" if text.endswith("\n") else "\n")
    return 0 if verify_ok else 1


def verify_preflight(reg: dict | None = None) -> tuple[list[dict], bool]:
    """TR1 轻量验收：无 verifyScript 须显式 verifyPolicy；有路径但缺文件=fail。"""
    reg = reg or _load_registry()
    results: list[dict] = []
    for it in reg.get("specItems", []):
        script = it.get("verifyScript")
        if not script:
            if "verifyPolicy" not in it:
                results.append(
                    {
                        "checkId": it["checkId"],
                        "status": "fail",
                        "reason": "missing verifyPolicy (required when no verifyScript)",
                    }
                )
                continue
            policy = it["verifyPolicy"]
            if policy not in VERIFY_POLICIES:
                results.append(
                    {
                        "checkId": it["checkId"],
                        "status": "fail",
                        "reason": f"invalid verifyPolicy={policy!r}",
                    }
                )
                continue
            results.append(
                {
                    "checkId": it["checkId"],
                    "status": "skip",
                    "reason": "no verifyScript",
                    "verifyPolicy": policy,
                    "note": "TR1 skip ≠ PASS",
                }
            )
            continue
        sp = ROOT / script
        if not sp.is_file():
            results.append({"checkId": it["checkId"], "status": "fail", "reason": f"missing {script}"})
            continue
        results.append({"checkId": it["checkId"], "status": "script_ok", "verifyScript": script})
    ok = not any(r.get("status") == "fail" for r in results)
    return results, ok


def cmd_verify(release_id: str | None) -> int:
    results, ok = verify_preflight()
    print(json.dumps({"releaseId": release_id, "ok": ok, "results": results}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


def main() -> int:
    p = argparse.ArgumentParser(description="vcompany spec registry runner (TR1)")
    sub = p.add_subparsers(dest="cmd", required=True)
    pub = sub.add_parser("publish", help="freeze spec doc hashes into spec-releases/")
    pub.add_argument("--release", required=True)
    pl = sub.add_parser("plan", help="print spawn/verify plan (no spawn)")
    pl.add_argument("--release", default=None)
    pl.add_argument("--write", action="store_true", help="write data/spec-runs/plan-{release}.json")
    pl.add_argument("--out", type=Path, default=None, help="override output path")
    vf = sub.add_parser("verify", help="check verify scripts exist (TR1 lightweight)")
    vf.add_argument("--release", default=None)
    rn = sub.add_parser("run", help="execute spawns (M1; TR1 not enabled)")
    rn.add_argument("--release", required=True)
    args = p.parse_args()
    if args.cmd == "publish":
        return cmd_publish(args.release)
    if args.cmd == "plan":
        out = args.out
        if args.write and not out:
            rid = args.release or f"draft-{datetime.now().strftime('%Y%m%d')}"
            out = RUNS_DIR / f"plan-{rid}.json"
        return cmd_plan(args.release, out)
    if args.cmd == "verify":
        return cmd_verify(args.release)
    if args.cmd == "run":
        print("TR1: `run` not enabled — use plan + manual spawn; see TR1-规范注册与执行落地_V1.md", file=sys.stderr)
        return 2
    return 1


if __name__ == "__main__":
    sys.exit(main())
