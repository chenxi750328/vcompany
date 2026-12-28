#!/usr/bin/env python3
"""DSH 0.1.0-rc.6 → 0.2.0-rc.2 预设迁移器

把旧版散装预设目录 `$DSH_HOME/.agent-presets/<id>/{preset.yml,agent.cordis.yml}`
转成新版要求的 **bundle 包**：`<out>/<id>/{package.json,cordis.patch.yml}`。

依据（新版随包官方文档）：
  @deepseek-ai/dsh-agent-preset/skills/editing-cordis-compositions/SKILL.md
  "a user preset was a directory $DSH_HOME/.agent-presets/<id>/ ... Nothing reads that
   directory any more. To migrate one, create a bundle ... whose declaration takes `id`
   from the directory name, `name`, `description`, and `order` from `preset.yml`, and
   `plugins` from `agent.cordis.yml` verbatim; check each plugin name ... because
   packages renamed since the preset was written fail at activation."

“verbatim” 的实现方式：**原文行整体缩进搬移**（不做 YAML 解析/重排），
这样 `!!js` 自定义标签、注释、多行块全部无损。

用法：
    python3 dsh02-migrate-presets.py --src ~/.dsh/.agent-presets --out /tmp/dsh-bundles
    python3 dsh02-migrate-presets.py ... --media-src <旧 dsh-tool-media 包目录> --dry-run
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

# 停发/改名的包 → 新版对应物。依据：新版内置 standard 预设的写法
# (dsh-web-app/presets/standard.patch.yml:119-124 挂 @deepseek-ai/dsh-workflow-ptc
#  且 config: {provider: spawn} 与旧 worker-thread 完全一致)
RENAME = {
    "@deepseek-ai/dsh-workflow-worker-thread": "@deepseek-ai/dsh-workflow-ptc",
    # 本项目自研、从未发布的插件：换到自己的 scope（预设里的挂载名同步改）
    "@deepseek-ai/dsh-tool-media": "@vcompany/dsh-tool-media",
}

DECLARATION_PLUGIN = "@deepseek-ai/dsh-agent-preset"
MEDIA_PKG_NAME = "@vcompany/dsh-tool-media"
HARNESS_VERSION = "0.2.0-rc.2"

# ── 插件 config 字段改名（旧字段 → 新字段）────────────────────────────────────
# 只在**该插件自己的条目块内**改，避免误伤别的插件里同名的键。
#
# dsh-persona（实测 0.1.0-rc.6 → 0.2.0-rc.2）：
#   旧 Config = { text: required, complete, includeRuntimeContext }   → 单段 section
#                PERSONA_SECTION = "deployment:persona"（PERSONA_ORDER = 0）
#   新 Config = { prefix: required, suffix: default "", complete, includeRuntimeContext }
#                PERSONA_PREFIX_SECTION = "deployment:persona-prefix"（顺序改由注册表给）
#                PERSONA_SUFFIX_SECTION = "deployment:persona-suffix"
#   → 旧 text 就是"人设正文"，对应新 prefix；不改则每个预设都报
#     "$.prefix missing required value"，整个预设 broken（roster 里可见）。
ENTRY_KEY_RENAME = {
    "@deepseek-ai/dsh-persona": {"text": "prefix"},
}

# ── persona 正文里的路径改写 ─────────────────────────────────────────────────
# 旧措辞"本预设目录下"在新版已无意义：`.agent-presets/<id>/` 不再是活目录，
# 记忆必须指向一个**迁移后依然存在**的绝对路径。
# 唯一权威文件（2026-09-30 总裁定；QW 侧 21–23 条已并入，副本差异归零）：
# ── 条目 config 注入（只改 0.2 的 bundle；老 preset 源文件保持原样）────────────
# dsh-compaction-basic 在 0.2 新增 `headroomTokens`，**默认 65536**：
#     pressureBudget = (contextWindow − maxTokens) − headroomTokens
# 本地小窗口模型代入即变负数（64K: (65536−8192)−65536 = −8192）→ 插件抛
# TargetPressureConfigError → **该模型永不自动压缩**（静默，只告警一次）。
# 后果实测：上下文涨到 65530/65536 → 单轮只剩 ~130 token 可写 → max-tokens 级联。
# 0.1 没有这个键（且 0.1 会校验未知键 → 加老侧会报错），所以只注入 0.2 侧。
# 4096 的取值：pressureBudget = 57344−4096 = 53248 → 阈值 min(52428, 53248) = 52428，
# 与 0.1 的实际行为（min(0.8×window, window−maxTokens)）一致。
ENTRY_CONFIG_INJECT = {
    "@deepseek-ai/dsh-compaction-basic": {
        # 压力预算用：pressureBudget = (contextWindow − maxTokens) − headroomTokens
        # 64K 模型：(65536−8192)−4096 = 53248 > 0（默认 65536 会算出 −8192 → 永不压缩）
        "headroomTokens": 4096,
        # ⚠️ 摘要输出预算**必须显式给**：它默认继承 headroomTokens，
        #    只给 headroomTokens=4096 会连累摘要也被截到 4096 →
        #    compaction/end 报 "summarization truncated at the token cap (incomplete checkpoint)"
        #    → 上下文减不下去 → 继续截断（2026-10-01 实测踩到）
        # 摘要**实际生效**的上限不是这里，而是"摘要所用模型"自己声明的 maxTokens
        # （实测：这里写 32768，调用仍按 64k 变体的 8192 被截 → incomplete checkpoint）。
        # 所以给一个和摘要模型匹配的值即可，真正的解法是换一个够大的摘要模型 ↓
        "maxTokens": 8192,
        # 【关键】摘要**跟随会话自己的模型**：这两个键必须**成对省略**（不能只写一个）。
        #   省略后 compaction-basic 回落到该会话最近一次路由的 provider/model
        #   （summarizeWithLlm: target = configured ?? latest ?? agentTarget）：
        #     云端会话（DP/FLASH…，窗口 1M）→ 用云端模型压缩；
        #     本地 QW 会话（qwen3.8:27b-64k）→ 用本机 64K 变体压缩。
        #   ❌ 2026-10-02 事故：这里曾被一律 pin 成 ollama/qwen3.8:27b-64k，
        #      于是 1M 窗口的云端会话把 ~40 万 token 前缀 replay 给 64K 窗口的本机模型
        #      → 每次压缩跑满 5 分钟 pi-ai idle timeout → 每条消息都卡死重压，
        #      「陈小九-DP」整会话 138 轮只有 1 次压缩成功。不要再 pin 死。 ↓
        # 阈值回**默认 0.8**（= 0.1 的实际行为 min(0.8×window, pressureBudget) = 52428）。
        #   ❌ 曾一度设成 0.4，理由是"本机模型 8192 摘要预算写不下大提示词" —— 该前提被数据推翻：
        #      781207bb 会话里本机 ollama 模型摘要 99 次成功/4 次失败，
        #      摘要输入 26760–88998 tokens（中位 38408），预算同样 8192。它不怕大提示词。
        #      当时真正的失败原因是 maxTokens 默认继承 headroomTokens=4096（见上），不是阈值。
        #   代价：0.4 → 64K 窗口在 26.2K 就压、默认 retainRatio 0.16 只留 9.2K，
        #      每次只容得下 ~17K 新内容；而这些会话单轮就能涨 30–60K（一轮 12–20 个工具调用）
        #      → 实测 QW1001 达 0.5 轮/次（每轮压 2 次），比 0.1 的 1.2 轮/次密 2.4 倍。
        #   0.8 → 52.4K 触发，每次容得下 ~43K 新内容，频率回到 0.1 水平。
        #   注意：窗口 <65536 的变体（16k/32k）有效阈值受 pressureBudget 约束，仍会自动收紧。
        "thresholdRatio": 0.8,
    },
}

MEMORY_FILE = "/home/cx/dptest/memory/MEMORY.md"
PERSONA_TEXT_REWRITES = [
    ("每次会话开始时先读取 memory/MEMORY.md（本预设目录下），它是你的长期记忆库；重要新事实要及时写入。",
     f"每次会话开始时先读取 `{MEMORY_FILE}`（绝对路径，唯一权威），它是你的长期记忆库；重要新事实要及时写入。"),
]


def yaml_quote(value: str) -> str:
    """单引号 YAML 标量；内部单引号翻倍。"""
    return "'" + value.replace("'", "''") + "'"


def read_preset_meta(path: Path) -> dict:
    """从 preset.yml 取 name/description/order（不引入 yaml 依赖，按行解析）。"""
    meta: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^(name|description|order)\s*:\s*(.*)$", line)
        if not m:
            continue
        key, raw = m.group(1), m.group(2).strip()
        if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"":
            raw = raw[1:-1]
        meta[key] = raw
    return meta


def rename_entry_keys(body: str, key_map: dict[str, dict[str, str]]) -> tuple[str, int]:
    """按"条目块"范围改 config 键名：只改 name 命中 key_map 的那个条目块内的键。

    条目块 = 从 `- id: X` 起到下一个同级（或更浅）的 `- id:` 之前。
    """
    lines = body.splitlines()
    starts = [i for i, l in enumerate(lines) if re.match(r"^(\s*)- id:\s*\S", l)]
    renamed = 0
    for n, start in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(lines)
        block = lines[start:end]
        pkg = None
        for l in block:
            m = re.match(r"^\s+name:\s*['\"]?([^'\"]+)['\"]?\s*$", l)
            if m:
                pkg = m.group(1).strip()
                break
        mapping = key_map.get(pkg or "")
        if not mapping:
            continue
        for i in range(start, end):
            m = re.match(r"^(\s+)([A-Za-z_][\w-]*):(.*)$", lines[i])
            if m and m.group(2) in mapping:
                lines[i] = f"{m.group(1)}{mapping[m.group(2)]}:{m.group(3)}"
                renamed += 1
    return "\n".join(lines) + "\n", renamed


def inject_entry_config(body: str, targets: dict[str, dict[str, str]]) -> tuple[str, int]:
    """给指定插件的条目块注入 config 键（已有 config 则合并，缺失则新建块）。"""
    lines = body.splitlines()
    starts = [i for i, l in enumerate(lines) if re.match(r"^(\s*)- id:\s*\S", l)]
    added = 0
    for n in range(len(starts) - 1, -1, -1):          # 倒序插入，避免下标漂移
        start = starts[n]
        end = starts[n + 1] if n + 1 < len(starts) else len(lines)
        block = lines[start:end]
        name_line = cfg_line = None
        for j, l in enumerate(block):
            m = re.match(r"^(\s+)name:\s*['\"]?([^'\"]+)['\"]?\s*$", l)
            if m and name_line is None:
                name_line = (j, len(m.group(1)), m.group(2).strip())
            if re.match(r"^\s+config:\s*$", l):
                cfg_line = j
        if name_line is None:
            continue
        j, ind, pkg = name_line
        mapping = targets.get(pkg)
        if not mapping:
            continue
        pad = " " * ind
        if cfg_line is None:
            ins = [pad + "config:"] + [pad + "  %s: %s" % (k, v) for k, v in mapping.items()]
            lines[start + j + 1:start + j + 1] = ins
            added += len(mapping)
        else:
            # 已有 config：追加缺失键（插在 config 行之后）
            ins = [pad + "  %s: %s" % (k, v) for k, v in mapping.items()]
            lines[start + cfg_line + 1:start + cfg_line + 1] = ins
            added += len(mapping)
    return "\n".join(lines) + "\n", added

def rewrite_persona_text(body: str, rewrites: list[tuple[str, str]]) -> tuple[str, int]:
    """只改 persona 条目块内的正文（记忆路径等），不动别的插件。"""
    lines = body.splitlines()
    starts = [i for i, l in enumerate(lines) if re.match(r"^(\s*)- id:\s*\S", l)]
    hits = 0
    for n, start in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(lines)
        block = lines[start:end]
        pkg = None
        for l in block:
            m = re.match(r"^\s+name:\s*['\"]?([^'\"]+)['\"]?\s*$", l)
            if m:
                pkg = m.group(1).strip()
                break
        if pkg != "@deepseek-ai/dsh-persona":
            continue
        for i in range(start, end):
            for old, new in rewrites:
                if old in lines[i]:
                    lines[i] = lines[i].replace(old, new)
                    hits += 1
    return "\n".join(lines) + "\n", hits


def transplant(body: str, rename: dict[str, str]) -> tuple[str, int]:
    """把 agent.cordis.yml 正文整体缩进到 plugins: 之下，并按 rename 改名。"""
    out_lines: list[str] = []
    renamed = 0
    for line in body.splitlines():
        if line.strip():
            out_lines.append(" " * 10 + line)
        else:
            out_lines.append("")
    text = "\n".join(out_lines).rstrip() + "\n"
    for old, new in rename.items():
        hits = text.count(old)
        if hits:
            text = text.replace(old, new)
            renamed += hits
    return text, renamed


def build_preset_bundle(preset_dir: Path, out_root: Path, rename: dict[str, str]) -> dict:
    pid = preset_dir.name
    meta = read_preset_meta(preset_dir / "preset.yml")
    body = (preset_dir / "agent.cordis.yml").read_text(encoding="utf-8")
    plugins, renamed = transplant(body, rename)
    plugins, key_renamed = rename_entry_keys(plugins, ENTRY_KEY_RENAME)
    plugins, text_rewritten = rewrite_persona_text(plugins, PERSONA_TEXT_REWRITES)
    plugins, cfg_injected = inject_entry_config(plugins, ENTRY_CONFIG_INJECT)

    dest = out_root / pid
    dest.mkdir(parents=True, exist_ok=True)

    pkg = {
        "name": f"@vcompany/dsh-preset-{pid}",
        "version": "1.0.0",
        "private": True,
        "type": "module",
        "description": meta.get("description", f"vcompany agent preset {pid}"),
        "dsh": {"bundle": {"patch": "./cordis.patch.yml"}},
        "files": ["cordis.patch.yml"],
    }
    (dest / "package.json").write_text(
        json.dumps(pkg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    head = [
        f"# vcompany agent preset '{pid}' — migrated from",
        f"# $DSH_HOME/.agent-presets/{pid}/ (legacy layout, no longer read by 0.2.0-rc.2).",
        "# Generated by tools/dsh02-migrate-presets.py — `plugins:` is the legacy",
        "# agent.cordis.yml transplanted verbatim (only package renames applied).",
        "- insert:",
        f"    - id: preset-{pid}",
        f"      name: '{DECLARATION_PLUGIN}'",
        "      config:",
        f"        id: {pid}",
    ]
    if "name" in meta:
        head.append(f"        name: {yaml_quote(meta['name'])}")
    if "description" in meta:
        head.append(f"        description: {yaml_quote(meta['description'])}")
    if "order" in meta:
        head.append(f"        order: {meta['order']}")
    head.append("        plugins:")
    (dest / "cordis.patch.yml").write_text("\n".join(head) + "\n" + plugins, encoding="utf-8")

    return {
        "id": pid,
        "bundle": pkg["name"],
        "dir": str(dest),
        "name": meta.get("name", pid),
        "plugin_entries": sum(1 for l in body.splitlines() if l.startswith("- id:")),
        "renamed": renamed,
        "key_renamed": key_renamed,
        "text_rewritten": text_rewritten,
        "cfg_injected": cfg_injected,
    }


def build_media_bundle(media_src: Path, out_root: Path) -> dict:
    """自研媒体插件（understand_video / generate_image / generate_video）转成可安装包。"""
    dest = out_root / "dsh-tool-media"
    lib = dest / "lib"
    lib.mkdir(parents=True, exist_ok=True)
    shutil.copy2(media_src / "lib" / "index.js", lib / "index.js")

    old = json.loads((media_src / "package.json").read_text(encoding="utf-8"))
    pkg = {
        "name": MEDIA_PKG_NAME,
        "version": f"1.0.0",
        "private": True,
        "type": "module",
        "description": old.get("description", "vcompany multimodal tools"),
        "main": "lib/index.js",
        "exports": {".": {"default": "./lib/index.js"}, "./package.json": "./package.json"},
        # 与目标 harness 同版；旧的 ^0.1.0-rc.6 peer 在新版上会被版本门禁拦下
        "peerDependencies": {
            "@deepseek-ai/dsh-tools": HARNESS_VERSION,
            "@deepseek-ai/cordis": "~4.0.4",
        },
        "dependencies": {"@deepseek-ai/schemastery": "~3.18.4"},
        "dsh": {"bundle": {"patch": "./cordis.patch.yml"}},
        "files": ["lib/index.js", "cordis.patch.yml"],
    }
    (dest / "package.json").write_text(
        json.dumps(pkg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (dest / "cordis.patch.yml").write_text(
        "# 本包不带自己的挂载：由挂载它的预设（vcompany-chenxiaojiu）按包名引用。\n"
        "# 空 patch 合法，并让它可被 plugin_manager 统一管理。\n[]\n",
        encoding="utf-8",
    )
    return {"bundle": MEDIA_PKG_NAME, "dir": str(dest)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=str(Path.home() / ".dsh" / ".agent-presets"))
    ap.add_argument("--out", default="/tmp/dsh-bundles")
    ap.add_argument("--media-src", default="")
    ap.add_argument("--only", default="", help="只转这些 id（逗号分隔，调试用）")
    ap.add_argument("--profile-patch", default="",
                    help="同时改写这个 profile patch 里的旧包名（如 profiles/<p>/cordis.patch.yml）")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    src, out = Path(args.src), Path(args.out)
    if not src.is_dir():
        print(f"源目录不存在: {src}", file=sys.stderr)
        return 2
    presets = sorted(p for p in src.iterdir() if p.is_dir() and (p / "agent.cordis.yml").is_file())
    if args.only:
        keep = {x.strip() for x in args.only.split(",")}
        presets = [p for p in presets if p.name in keep]
    if not presets:
        print("没找到可迁移的预设", file=sys.stderr)
        return 2

    report = {"presets": [], "media": None, "renames": RENAME}

    # profile patch 里也可能挂着被改名的包（我们的 web profile 就挂了 tool-media），
    # 漏改会在 boot 时报 "<n> entry did not activate"。
    if args.profile_patch:
        pp = Path(args.profile_patch)
        if not pp.is_file():
            print(f"profile patch 不存在: {pp}", file=sys.stderr)
            return 2
        text = pp.read_text(encoding="utf-8")
        hits = {old: text.count(old) for old in RENAME if text.count(old)}
        report["profile_patch"] = {"path": str(pp), "rewrites": hits}
        if hits and not args.dry_run:
            for old, new in RENAME.items():
                text = text.replace(old, new)
            pp.with_name(pp.name + ".pre-migration").write_text(
                pp.read_text(encoding="utf-8"), encoding="utf-8")
            pp.write_text(text, encoding="utf-8")
        print(f"profile patch 改写: {hits or '无需改动'} → {pp}")

    if not args.dry_run:
        out.mkdir(parents=True, exist_ok=True)

    total_renamed = 0
    total_key_renamed = 0
    total_text_rewritten = 0
    total_cfg_injected = 0
    for p in presets:
        info = build_preset_bundle(p, out, RENAME) if not args.dry_run else {
            "id": p.name,
            "bundle": f"@vcompany/dsh-preset-{p.name}",
            "dir": str(out / p.name),
            "name": read_preset_meta(p / "preset.yml").get("name", p.name),
            "plugin_entries": sum(
                1 for l in (p / "agent.cordis.yml").read_text(encoding="utf-8").splitlines()
                if l.startswith("- id:")
            ),
            "renamed": sum(
                (p / "agent.cordis.yml").read_text(encoding="utf-8").count(k) for k in RENAME
            ),
            "key_renamed": 0,
        }
        total_renamed += info["renamed"]
        total_key_renamed += info.get("key_renamed", 0)
        total_text_rewritten += info.get("text_rewritten", 0)
        total_cfg_injected += info.get("cfg_injected", 0)
        report["presets"].append(info)

    if args.media_src:
        ms = Path(args.media_src)
        if not (ms / "lib" / "index.js").is_file():
            print(f"媒体插件源不完整: {ms}/lib/index.js", file=sys.stderr)
            return 2
        report["media"] = (build_media_bundle(ms, out) if not args.dry_run
                           else {"bundle": MEDIA_PKG_NAME, "dir": str(out / "dsh-tool-media")})

    if not args.dry_run:
        (out / "MANIFEST.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    print(f"预设 bundle: {len(report['presets'])} 个 → {out}")
    for info in report["presets"]:
        flag = f"  (改名 {info['renamed']})" if info["renamed"] else ""
        print(f"  {info['id']:<32} 挂载 {info['plugin_entries']:>2} 条{flag}")
    if report["media"]:
        print(f"媒体插件 bundle: {report['media']['bundle']} → {report['media']['dir']}")
    print(f"合计：包名改写 {total_renamed} 处；config 键改写 {total_key_renamed} 处；"
          f"persona 正文改写 {total_text_rewritten} 处；条目 config 注入 {total_cfg_injected} 处")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
