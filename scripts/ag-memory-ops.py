#!/usr/bin/env python3
"""全 AG 记忆操作 CLI · Skill 真源：skills/ag-memory-ops/SKILL.md

子命令:
  consolidate  机读整理 transcript → memory/ + 近期记忆.md
  restore      输出 read_order + vectorRuntime（整理后按序读盘）
  save         输出落盘清单（人工摘要由 AG 写入）

用法:
  python3 scripts/ag-memory-ops.py consolidate [--force|--if-stale] [--member human-vp]
  python3 scripts/ag-memory-ops.py restore [--member ag-chenfangzhu]
  python3 scripts/ag-memory-ops.py save [--identity 陈方柱]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
VC = Path("/home/cx/vcompany")
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from ag_memory_consolidate_lib import (  # noqa: E402
    build_member_cfg,
    read_current_identity,
    resolve_member_id,
    tick_memory_consolidate,
)

SKILL_PATH = VC / "skills/ag-memory-ops/SKILL.md"
SCHEMA = "ag-memory-ops-v1"
TEAM_MEMBERS = VC / "data/team-members.json"


def _today_daily(cfg: dict) -> str:
    d = Path(cfg.get("daily_memory_dir") or "/home/cx/agentfuture/memory")
    return str(d / f"{datetime.now().strftime('%Y-%m-%d')}.md")


def _long_memory_path(recent: str) -> str | None:
    p = Path(recent)
    if p.parent.is_dir():
        mem = p.parent / "MEMORY.md"
        if mem.is_file():
            return str(mem)
    return None


def _openclaw_agent_id(member_id: str) -> str | None:
    if not TEAM_MEMBERS.is_file():
        return None
    try:
        tm = json.loads(TEAM_MEMBERS.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    row = next((m for m in tm.get("members") or [] if m.get("memberId") == member_id), None)
    return (row or {}).get("openclawAgentId")


def vector_runtime(member_id: str) -> dict:
    """运行时记忆：叙事 CLI + VC 向量索引（L5 AG-MEM）。"""
    from ag_memory_index_lib import embed_config, member_paths  # noqa: E402

    oc_id = _openclaw_agent_id(member_id)
    paths = member_paths(member_id)
    emb = embed_config()
    idx_path = paths["vectorIndexPath"]
    return {
        "narrativeCli": "scripts/ag-memory-ops.py",
        "narrativeBackend": "ag_memory_consolidate_lib → registry 路径（Markdown 真源）",
        "memoryDir": str(paths["memoryDir"]),
        "vectorIndex": {
            "enabled": True,
            "indexCli": "scripts/ag-memory-index.py",
            "searchCli": "scripts/ag-memory-search.py",
            "indexPath": str(idx_path),
            "indexExists": idx_path.is_file(),
            "embed": emb,
        },
        "cursorKeywordRecall": {
            "enabled": member_id == "human-vp",
            "lib": "scripts/ag_memory_recall_lib.py",
            "note": "IDE hook 关键词 grep（FTS 降级）；语义检索用 ag-memory-search",
        },
        "openclawVector": {
            "enabled": bool(oc_id),
            "plugin": "memory-core",
            "tools": ["memory_search", "memory_get"],
            "openclawAgentId": oc_id,
            "indexStore": str(idx_path),
            "adapterNote": "OpenClaw 应消费 VC index；~/.openclaw/memory 迁移期见 L5-LEAK-MEM-1",
            "cliSearch": f"python3 scripts/ag-memory-search.py --member {member_id} --query \"…\"",
        },
    }


def build_read_order(cfg: dict, *, member_id: str) -> list[str]:
    order: list[str] = []
    if cfg.get("recovery_doc") and Path(cfg["recovery_doc"]).is_file():
        order.append(cfg["recovery_doc"])
    long_p = _long_memory_path(cfg.get("recent_memory_path") or cfg.get("recentMemory") or "")
    if long_p:
        order.append(long_p)
    recent = cfg.get("recent_memory_path") or cfg.get("recentMemory")
    if recent and Path(recent).is_file():
        order.append(recent)
    daily = _today_daily(cfg)
    if Path(daily).is_file():
        order.append(daily)
    if member_id == "human-vp":
        go = VC / "data/vp-go-queue.json"
        if go.is_file():
            order.append(str(go))
        brief_dir = VC / "data/human-vp/outbox"
        if brief_dir.is_dir():
            briefs = sorted(brief_dir.glob("president-brief-*.json"), reverse=True)
            if briefs:
                order.append(str(briefs[0]))
    return order


def cmd_consolidate(args: argparse.Namespace) -> int:
    mid, prof = resolve_member_id(args.member or args.identity)
    cfg = build_member_cfg(mid, prof)
    mem = tick_memory_consolidate(
        member_id=mid,
        if_stale=args.if_stale and not args.force,
        force=args.force or (not args.if_stale),
        dry_run=args.dry_run,
        trigger=args.trigger or "ag_memory_ops",
    )
    index_result = None
    if not args.dry_run and mem.get("ok", True):
        try:
            from ag_memory_index_lib import index_member  # noqa: E402

            index_result = index_member(mid)
        except Exception as e:
            index_result = {"ok": False, "error": str(e)[:200]}
    out = {
        "ok": True,
        "schema": SCHEMA,
        "action": "consolidate",
        "skill": str(SKILL_PATH),
        "identity": read_current_identity(),
        "memberId": mid,
        "displayName": cfg.get("display_name") or prof.get("displayName"),
        "memory_consolidate": mem,
        "memory_index": index_result,
        "read_order": build_read_order(cfg, member_id=mid),
        "vectorRuntime": vector_runtime(mid),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    mid, prof = resolve_member_id(args.member or args.identity)
    cfg = build_member_cfg(mid, prof)

    mem = None
    if args.with_consolidate:
        mem = tick_memory_consolidate(
            member_id=mid,
            if_stale=not args.force,
            force=args.force,
            trigger="ag_memory_ops_restore",
        )

    out = {
        "ok": True,
        "schema": SCHEMA,
        "action": "restore",
        "skill": str(SKILL_PATH),
        "identity": read_current_identity(),
        "memberId": mid,
        "displayName": cfg.get("display_name") or prof.get("displayName"),
        "memory_consolidate": mem,
        "read_order": build_read_order(cfg, member_id=mid),
        "vectorRuntime": vector_runtime(mid),
        "report": {
            "max_sentences": 15,
            "must_include": ["当前 GO", "TR1 门径", "昨今总裁裁定"] if mid == "human-vp" else ["身份", "当前任务", "近期决策"],
        },
        "hint": "叙事真源：read_order；语义检索：vectorRuntime.openclawVector（仅 OpenClaw 会话）",
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_save(args: argparse.Namespace) -> int:
    mid, prof = resolve_member_id(args.member or args.identity)
    cfg = build_member_cfg(mid, prof)
    recent = cfg.get("recent_memory_path") or cfg.get("recentMemory") or ""
    daily = _today_daily(cfg)
    long_p = _long_memory_path(recent) or (str(Path(recent).parent / "MEMORY.md") if recent else "")

    out = {
        "ok": True,
        "schema": SCHEMA,
        "action": "save",
        "skill": str(SKILL_PATH),
        "memberId": mid,
        "displayName": cfg.get("display_name") or prof.get("displayName"),
        "write_targets": {
            "recent": recent,
            "daily": daily,
            "long_principles": long_p,
        },
        "section_title": f"## {datetime.now().strftime('%Y-%m-%d')}（保存记忆 · {datetime.now().strftime('%H:%M')}）",
        "report": {"max_sentences": 15, "must_list_written_paths": True},
        "vectorRuntime": vector_runtime(mid),
        "hint": "先 consolidate --force，再人工写 write_targets；OpenClaw 向量需另行 memory index",
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def _add_member_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--member", help="memberId e.g. human-vp, ag-chenfangzhu")
    p.add_argument("--identity", help="displayName 或恢复记忆 hint")


def main() -> int:
    ap = argparse.ArgumentParser(description="全 AG 记忆整理·恢复·保存（Skill 配套 CLI）")
    _add_member_args(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("consolidate", help="机读整理 transcript")
    _add_member_args(c)
    c.add_argument("--if-stale", action="store_true")
    c.add_argument("--force", action="store_true")
    c.add_argument("--dry-run", action="store_true")
    c.add_argument("--trigger", default="cli")

    r = sub.add_parser("restore", help="恢复记忆读序（默认先 if-stale 整理）")
    _add_member_args(r)
    r.add_argument("--no-consolidate", dest="with_consolidate", action="store_false")
    r.set_defaults(with_consolidate=True)
    r.add_argument("--force", action="store_true", help="整理时 --force")

    s = sub.add_parser("save", help="保存记忆落盘清单")
    _add_member_args(s)

    args = ap.parse_args()
    if args.cmd == "consolidate":
        return cmd_consolidate(args)
    if args.cmd == "restore":
        return cmd_restore(args)
    if args.cmd == "save":
        return cmd_save(args)
    return 1


if __name__ == "__main__":
    sys.exit(main())
