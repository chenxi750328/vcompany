#!/usr/bin/env python3
"""总裁台 · 常用命令（对齐 .cursor/commands + 总裁台发令宏）。"""
from __future__ import annotations

import re
from pathlib import Path

VC = Path("/home/cx/vcompany")
COMMANDS_DIR = VC / ".cursor/commands"

# 总裁台可发令的聊天宏（非 IDE slash）
PRESIDENT_CHAT_MACROS: tuple[dict, ...] = (
    # TSK-DEL-1106 AC⑥：原 memory-restore / memory-consolidate / memory-save 三个宏
    # 指向不存在的 actions：/home/cx/vcompany/scripts/ag-memory-ops.py（仅在
    # feature/ag-memory-wo-executor 分支）⇒ 触发必报「脚本不存在」。按 AC 删除宏
    # （该旧方案已判作废，唯一真源=mem0 一套，见 TSK-DEL-1106 AC③）。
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
