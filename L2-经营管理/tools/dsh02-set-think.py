#!/usr/bin/env python3
"""把 think 档位放开为 low/medium/high，并把默认推理档降到 medium（幂等）。

只改 0.2 并行实例的 profile patch（`~/.dsh-02/profiles/web/cordis.patch.yml`）。
背景：
  · 界面里"推理等级"能选几档，取决于**模型条目自己声明的** reasoningEfforts；
    原来 ollama/flash-next 全部只声明 {high: high}（flash-next 是 {low: low}）→ 界面只有一档。
    实测 ollama 遵守 low/medium/high（low 思考 438 字符 / high 1058 字符），所以可以放开。
  · agent 默认档原来没写（或 high）→ 一律改成 medium：思考量降下来，截断概率大幅下降。
用法：
    python3 dsh02-set-think.py [--patch <path>] [--dry-run]
退出码：0 完成（含"已经是目标状态"）；2 找不到文件/结构不符。
"""
from __future__ import annotations

import re
import shutil
import sys
import time
from pathlib import Path

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

DEFAULT_PATCH = Path.home() / ".dsh-02" / "profiles" / "web" / "cordis.patch.yml"
LOCAL_PROVIDERS = ("ollama", "flash-next")     # 只动本地自建通道，云端 provider 的声明原样保留
LEVELS = ("low", "medium", "high")


def open_ladder(text: str) -> tuple[str, int]:
    """把 LOCAL_PROVIDERS 下 `reasoningEfforts:` 的档位替换为 low/medium/high。"""
    lines = text.splitlines()
    out, i, provider, changed = [], 0, None, 0
    while i < len(lines):
        line = lines[i]
        m = re.match(r"^      ([A-Za-z0-9_-]+):\s*$", line)
        if m:
            provider = m.group(1)
        m2 = re.match(r"^(\s+)reasoningEfforts:\s*$", line)
        if m2 and provider in LOCAL_PROVIDERS:
            indent = len(m2.group(1))
            # 已是三档则原样保留（幂等）
            nxt = lines[i + 1:i + 1 + len(LEVELS)]
            already = all(
                re.match(r"^\s{%d,}%s:\s*%s\s*$" % (indent + 2, lv, lv), n) for lv, n in zip(LEVELS, nxt)
            ) and len(nxt) == len(LEVELS)
            if already:
                out.extend(lines[i:i + 1 + len(LEVELS)])
                i += 1 + len(LEVELS)
                continue
            i += 1
            while i < len(lines) and re.match(r"^\s{%d,}\S" % (indent + 2), lines[i]):
                i += 1
            out.append(" " * indent + "reasoningEfforts:")
            for lv in LEVELS:
                out.append(" " * (indent + 2) + "%s: %s" % (lv, lv))
            changed += 1
            continue
        out.append(line)
        i += 1
    return "\n".join(out) + "\n", changed


def set_default_effort(text: str, effort: str = "medium") -> tuple[str, bool]:
    """把 agent-default-model 的 reasoningEffort 设成 effort（缺则补一行）。"""
    m = re.search(r"(- id: agent-default-model\n  name: \"@deepseek-ai/dsh-agent-default-model\"\n"
                  r"  config:\n(?:    \S+: \S+\n)+)", text)
    if not m:
        raise SystemExit("找不到 agent-default-model 块（结构变了？）")
    block = m.group(1)
    if re.search(r"reasoningEffort: \S+", block):
        new = re.sub(r"reasoningEffort: \S+", "reasoningEffort: " + effort, block)
        changed = new != block
    else:
        new = block.rstrip("\n") + "\n    reasoningEffort: %s\n" % effort
        changed = True
    return text[:m.start()] + new + text[m.end():], changed


def main() -> int:
    ap = _UP()
    ap.add_argument("--patch", default=str(DEFAULT_PATCH))
    ap.add_argument("--effort", default="medium")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    p = Path(args.patch)
    if not p.is_file():
        print(f"找不到 patch: {p}", file=sys.stderr)
        return 2
    src = p.read_text(encoding="utf-8")
    out, ladders = open_ladder(src)
    out, effort_changed = set_default_effort(out, args.effort)

    if ladders == 0 and not effort_changed:
        print("已是目标状态（无需改动）")
        return 0
    if args.dry_run:
        print(f"[dry-run] 会放开 {ladders} 个模型的档位；默认 effort 改动={effort_changed}")
        return 0

    backup = p.with_name(p.name + ".bak-" + time.strftime("%m%d-%H%M%S"))
    shutil.copy2(p, backup)
    p.write_text(out, encoding="utf-8")
    print(f"档位放开 {ladders} 个模型；默认 effort 改动={effort_changed}")
    print(f"备份: {backup}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
