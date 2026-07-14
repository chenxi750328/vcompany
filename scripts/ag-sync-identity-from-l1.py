#!/usr/bin/env python3
"""L1 → .cursor/agents + OpenClaw harness sync (GENERATED-FROM-L1)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from ag_identity_lib import (  # noqa: E402
    SYNC_MARKER,
    build_subagent_md,
    load_roster_agents,
    openclaw_harness_path,
    read_l1_text,
)
from vcompany_paths import vcompany_root  # noqa: E402

PROJECT_AGENTS = vcompany_root() / ".cursor/agents"
USER_AGENTS = Path.home() / ".cursor/agents"


def _cursor_subagent_enabled(agent: dict) -> bool:
    if agent.get("cursorSubagent") is False:
        return False
    if str(agent.get("tier") or "") == "review_external":
        return False
    if str(agent.get("commChannel") or "") == "inbox_only":
        return False
    return True


def _should_sync(agent: dict) -> bool:
    return bool(agent.get("memberId") and (agent.get("slug") or agent.get("openclawAgentId")))


def sync_one(agent: dict, *, user_global: bool, dry_run: bool) -> dict:
    slug = agent.get("slug") or agent.get("openclawAgentId") or ""
    member_id = agent.get("memberId") or ""
    results: dict = {"memberId": member_id, "slug": slug, "ok": True, "paths": []}
    if not _should_sync(agent):
        results["ok"] = False
        results["error"] = "missing slug/memberId"
        return results
    body = build_subagent_md(agent, existing_agents_dir=PROJECT_AGENTS)
    if not body:
        results["skipped"] = "empty L1"
        return results
    if _cursor_subagent_enabled(agent):
        targets = [PROJECT_AGENTS / f"{slug}.md"]
        if user_global:
            targets.append(USER_AGENTS / f"{slug}.md")
        for t in targets:
            results["paths"].append(str(t))
            if not dry_run:
                t.parent.mkdir(parents=True, exist_ok=True)
                t.write_text(body + "\n", encoding="utf-8")
    else:
        results["cursorSubagent"] = "skipped_external"
        if not dry_run:
            for t in (PROJECT_AGENTS / f"{slug}.md", USER_AGENTS / f"{slug}.md"):
                if t.is_file():
                    t.unlink()
                    results.setdefault("removed", []).append(str(t))

    oc_path = openclaw_harness_path(agent)
    l1 = read_l1_text(agent)
    if l1:
        results["paths"].append(str(oc_path))
        if not dry_run:
            oc_path.parent.mkdir(parents=True, exist_ok=True)
            marker = f"<!-- {SYNC_MARKER} {agent.get('l1Path')} -->\n\n"
            oc_path.write_text(marker + l1 + "\n", encoding="utf-8")
    return results


def main() -> int:
    ap = argparse.ArgumentParser(description="Sync L1 AGENTS.md → cursor subagents + openclaw")
    ap.add_argument("--member", action="append", default=[], help="limit to memberId(s)")
    ap.add_argument("--user-global", action="store_true", help="also write ~/.cursor/agents")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    agents = load_roster_agents()
    if args.member:
        want = set(args.member)
        agents = [a for a in agents if a.get("memberId") in want]

    rows: list[dict] = []
    failed = 0
    for agent in agents:
        row = sync_one(agent, user_global=args.user_global, dry_run=args.dry_run)
        rows.append(row)
        if row.get("ok") is False and not row.get("skipped"):
            failed += 1

    out = {
        "ok": failed == 0,
        "synced": len([r for r in rows if r.get("paths")]),
        "failed": failed,
        "skipped": len([r for r in rows if r.get("skipped")]),
        "marker": SYNC_MARKER,
        "results": rows,
    }
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
