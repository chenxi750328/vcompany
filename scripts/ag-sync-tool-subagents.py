#!/usr/bin/env python3
"""F8 · 工具 Subagent L1 → .cursor/agents 同步。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from ag_identity_lib import SYNC_MARKER  # noqa: E402
from vcompany_paths import VC  # noqa: E402

REGISTRY = VC / "data/projects/vcompany-v1/tool-subagents.json"
PROJECT_AGENTS = VC / ".cursor/agents"
USER_AGENTS = Path.home() / ".cursor/agents"


def load_tool_agents() -> list[dict]:
    if not REGISTRY.is_file():
        return []
    data = json.loads(REGISTRY.read_text(encoding="utf-8"))
    return list(data.get("agents") or [])


def build_tool_subagent_md(entry: dict) -> str:
    slug = entry["slug"]
    l1_rel = entry["l1Path"]
    l1 = (VC / l1_rel).read_text(encoding="utf-8").strip()
    desc = entry.get("description") or slug
    model = entry.get("model") or "inherit"
    return (
        "---\n"
        f"name: {slug}\n"
        f"description: {desc}\n"
        f"model: {model}\n"
        "---\n\n"
        f"<!-- {SYNC_MARKER} {l1_rel} — 禁止手改；运行 "
        f"`python3 scripts/ag-sync-tool-subagents.py --slug {slug}` -->\n\n"
        f"{l1}\n"
    )


def sync_one(entry: dict, *, user_global: bool, dry_run: bool) -> dict:
    slug = entry["slug"]
    l1_path = VC / entry["l1Path"]
    if not l1_path.is_file():
        return {"slug": slug, "ok": False, "error": f"missing L1 {entry['l1Path']}"}
    body = build_tool_subagent_md(entry)
    targets = [PROJECT_AGENTS / f"{slug}.md"]
    if user_global:
        targets.append(USER_AGENTS / f"{slug}.md")
    paths = []
    if not dry_run:
        for t in targets:
            t.parent.mkdir(parents=True, exist_ok=True)
            t.write_text(body + "\n", encoding="utf-8")
            paths.append(str(t))
    else:
        paths = [str(t) for t in targets]
    return {"slug": slug, "ok": True, "paths": paths, "marker": SYNC_MARKER}


def main() -> int:
    ap = argparse.ArgumentParser(description="Sync tool subagent L1 → .cursor/agents")
    ap.add_argument("--slug", action="append", help="vc-wo-orchestrator (repeatable)")
    ap.add_argument("--no-user-global", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--gate", action="store_true")
    args = ap.parse_args()

    agents = load_tool_agents()
    if args.slug:
        want = set(args.slug)
        agents = [a for a in agents if a.get("slug") in want]

    synced, failed = [], []
    for entry in agents:
        r = sync_one(entry, user_global=not args.no_user_global, dry_run=args.dry_run)
        (synced if r.get("ok") else failed).append(r)

    out = {"ok": not failed, "synced": len(synced), "failed": len(failed), "results": synced, "errors": failed}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    if args.gate and failed:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
