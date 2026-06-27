#!/usr/bin/env python3
"""ag-memory-ops Skill 机械门禁（整理记忆/恢复记忆 三端固化验收）。"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

VC = Path("/home/cx/vcompany")
HOME = Path.home()


def _fail(msg: str) -> None:
    print(f"FAIL: {msg}", file=sys.stderr)


def main() -> int:
    failed: list[str] = []

    skill_vc = VC / "skills/ag-memory-ops/SKILL.md"
    skill_cursor = VC / ".cursor/skills/ag-memory-ops/SKILL.md"
    skill_global = HOME / ".cursor/skills/ag-memory-ops/SKILL.md"
    cli = VC / "scripts/ag-memory-ops.py"
    alias = VC / "scripts/vp-memory-ops.py"

    for p in (skill_vc, skill_cursor, skill_global, cli, alias):
        if not p.is_file():
            failed.append(f"missing {p}")

    reg_path = VC / "data/ag-memory-consolidate-registry.json"
    if reg_path.is_file():
        reg = json.loads(reg_path.read_text(encoding="utf-8"))
        if reg.get("skillRef") != "skills/ag-memory-ops/SKILL.md":
            failed.append("registry.skillRef not ag-memory-ops")
        if reg.get("cli") != "scripts/ag-memory-ops.py":
            failed.append("registry.cli not ag-memory-ops.py")
    else:
        failed.append(f"missing {reg_path}")

    tm_path = VC / "data/team-members.json"
    if tm_path.is_file():
        tm = json.loads(tm_path.read_text(encoding="utf-8"))
        vp = next((m for m in tm.get("members") or [] if m.get("memberId") == "human-vp"), None)
        refs = (vp or {}).get("skillRef") or []
        if "skills/ag-memory-ops/SKILL.md" not in refs:
            failed.append("team-members human-vp missing ag-memory-ops skillRef")
    else:
        failed.append(f"missing {tm_path}")

    for cmd in ("整理记忆.md", "恢复记忆.md"):
        if not (VC / ".cursor/commands" / cmd).is_file():
            failed.append(f"missing .cursor/commands/{cmd}")

    sys.path.insert(0, str(VC / "scripts"))
    from president_console_commands_lib import PRESIDENT_CHAT_MACROS  # noqa: E402

    ids = {m["id"] for m in PRESIDENT_CHAT_MACROS}
    for need in ("memory-restore", "memory-consolidate", "memory-save"):
        if need not in ids:
            failed.append(f"president macro missing {need}")

    if cli.is_file():
        r = subprocess.run(
            [sys.executable, str(cli), "restore", "--no-consolidate", "--member", "human-vp"],
            capture_output=True,
            text=True,
            cwd=str(VC),
            timeout=30,
        )
        if r.returncode != 0:
            failed.append(f"cli restore exit {r.returncode}: {r.stderr[:200]}")
        else:
            try:
                body = json.loads(r.stdout)
            except json.JSONDecodeError:
                failed.append("cli restore invalid JSON")
            else:
                if body.get("schema") != "ag-memory-ops-v1":
                    failed.append("cli restore wrong schema")
                if not body.get("read_order"):
                    failed.append("cli restore empty read_order")
                vr = body.get("vectorRuntime") or {}
                vidx = vr.get("vectorIndex") or {}
                if not vidx.get("indexPath"):
                    failed.append("cli restore missing vectorRuntime.vectorIndex.indexPath")
                if not vr.get("openclawVector", {}).get("openclawAgentId"):
                    failed.append("cli restore missing vectorRuntime.openclawAgentId")

    identity = HOME / ".openclaw/agents/vp-agent/agent/IDENTITY.md"
    if identity.is_file():
        text = identity.read_text(encoding="utf-8")
        if "ag-memory-ops" not in text:
            failed.append("vp-agent IDENTITY missing ag-memory-ops")
    else:
        failed.append(f"missing {identity}")

    if failed:
        for f in failed:
            _fail(f)
        return 1

    print(json.dumps({"ok": True, "gate": "ag-memory-ops-gate", "checks": 9}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
