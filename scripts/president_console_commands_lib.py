#!/usr/bin/env python3
"""总裁台 · 常用命令（对齐 .cursor/commands + 总裁台发令宏）。"""
from __future__ import annotations

import re
from pathlib import Path

VC = Path("/home/cx/vcompany")
COMMANDS_DIR = VC / ".cursor/commands"

# 总裁台可发令的聊天宏（非 IDE slash）
PRESIDENT_CHAT_MACROS: tuple[dict, ...] = (
    {
        "id": "memory-restore",
        "name": "恢复记忆",
        "slash": "/恢复记忆",
        "surface": "president_chat",
        "description": "Skill ag-memory-ops：CLI restore + 按 read_order 读盘，15 句汇报 GO/TR1",
        "requiresMember": ("human-vp-cursor", "human-vp", "human-vp-dual"),
        "skillRef": "skills/ag-memory-ops/SKILL.md",
        "prompt": "\n".join(
            [
                "陈小五，恢复记忆：",
                "1) 读 skills/ag-memory-ops/SKILL.md；",
                "2) 跑 python3 /home/cx/vcompany/scripts/ag-memory-ops.py restore；",
                "3) 按 JSON read_order 读盘；",
                "4) 15 句汇报：当前 GO、TR1 门径、昨今总裁裁定；",
                "5) 不要向我要手工操作。",
            ]
        ),
    },
    {
        "id": "memory-consolidate",
        "name": "整理记忆",
        "slash": "/整理记忆",
        "surface": "president_chat",
        "description": "Skill ag-memory-ops：transcript 机读整理进 近期记忆 + 日流水",
        "requiresMember": ("human-vp-cursor", "human-vp", "human-vp-dual"),
        "skillRef": "skills/ag-memory-ops/SKILL.md",
        "prompt": "\n".join(
            [
                "陈小五，整理记忆：",
                "1) 读 skills/ag-memory-ops/SKILL.md；",
                "2) 跑 python3 /home/cx/vcompany/scripts/ag-memory-ops.py consolidate --force；",
                "3) 汇报整理条数与写入路径；",
                "4) 不要向我要手工操作。",
            ]
        ),
    },
    {
        "id": "memory-save",
        "name": "保存记忆",
        "slash": None,
        "surface": "president_chat",
        "description": "Skill ag-memory-ops：consolidate + 人工摘要落盘",
        "requiresMember": ("human-vp-cursor", "human-vp", "human-vp-dual"),
        "skillRef": "skills/ag-memory-ops/SKILL.md",
        "prompt": "\n".join(
            [
                "陈小五，保存记忆：",
                "1) 读 skills/ag-memory-ops/SKILL.md；",
                "2) 跑 ag-memory-ops.py consolidate --force 再 save；",
                "3) 按 write_targets 写入 近期记忆.md + 今日 memory 流水；",
                "4) 15 句摘要回报已写入路径；",
                "5) 不要向我要手工操作。",
            ]
        ),
    },
    {
        "id": "go-brief",
        "name": "GO 简报",
        "slash": None,
        "surface": "president_chat",
        "description": "15 句：vp-go-queue 主拍 + 阻塞项",
        "requiresMember": ("human-vp-cursor", "human-vp", "human-vp-dual"),
        "prompt": (
            "陈小五，总裁简报：读 data/vp-go-queue.json 与活跃工单，"
            "15 句内说明主拍、阻塞、下一门禁；不要向我要手工操作。"
        ),
    },
)


def _parse_frontmatter(text: str) -> dict:
    if not text.startswith("---"):
        return {}
    m = re.match(r"^---\s*\n(.*?)\n---", text, re.DOTALL)
    if not m:
        return {}
    block = m.group(1)
    out: dict[str, str] = {}
    for line in block.splitlines():
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        out[key.strip()] = val.strip()
    return out


def list_president_commands() -> list[dict]:
    """surface=president_chat 可填入发令框；surface=ide 仅 IDE / 命令参考。"""
    items: list[dict] = [dict(x) for x in PRESIDENT_CHAT_MACROS]
    if COMMANDS_DIR.is_dir():
        for path in sorted(COMMANDS_DIR.glob("*.md")):
            try:
                meta = _parse_frontmatter(path.read_text(encoding="utf-8"))
            except OSError:
                continue
            if not meta:
                continue
            name = meta.get("name") or path.stem
            items.append(
                {
                    "id": meta.get("id") or path.stem,
                    "name": name,
                    "slash": name if name.startswith("/") else None,
                    "surface": "ide",
                    "description": meta.get("description") or "",
                    "category": meta.get("category") or "",
                    "docPath": str(path.relative_to(VC)),
                }
            )
    return items
