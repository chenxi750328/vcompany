#!/usr/bin/env python3
"""迁移保真度校验：把新版实例上"已激活的预设组合"与旧版源文件逐条对比。

思路：`agentPresets/read` 返回该预设**实际组合后的**文档（不是我们的输入文件），
对它和 `$DSH_HOME/.agent-presets/<id>/agent.cordis.yml` 各自抽取
`(id, name)` 树，做集合比对。允许的差异只有迁移规则里声明的改名。

用法：
    python3 dsh02-parity-check.py --url http://127.0.0.1:3099 --token <t> \
        --old ~/.dsh/.agent-presets [--only vcompany-chenxiaojiu]
退出码：0 全部一致；1 有差异；2 协议/连接错误。
"""
from __future__ import annotations

import http.cookiejar
import json
import re
import sys
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from importlib import import_module

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

_mig = import_module("dsh02-migrate-presets".replace("-", "_")) if False else None

RENAME = {
    "@deepseek-ai/dsh-workflow-worker-thread": "@deepseek-ai/dsh-workflow-ptc",
    "@deepseek-ai/dsh-tool-media": "@vcompany/dsh-tool-media",
}
KEY_RENAME = {("@deepseek-ai/dsh-persona", "text"): "prefix"}


def rpc(url: str, token: str, endpoint: str, args: dict):
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    try:
        op.open(f"{url}/?token={token}", timeout=20).read()
    except Exception:
        pass
    body = {"type": "client-request", "rpcId": str(uuid.uuid4()), "method": endpoint,
            "payload": {"args": args}}
    req = urllib.request.Request(f"{url}/api/{endpoint}", data=json.dumps(body).encode(),
                                headers={"content-type": "application/json"}, method="POST")
    with op.open(req, timeout=60) as resp:
        out = json.loads(resp.read())
    res = out.get("result", {})
    if not res.get("ok", True):
        raise RuntimeError(json.dumps(res.get("error"), ensure_ascii=False))
    return res.get("value")


def mounts_from_text(text: str) -> list[tuple[str, str]]:
    """从组合文本里抽 (id, name) 对（不解析 YAML：靠行结构，容忍 !!js 等标签）。"""
    out = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^(\s*)- id:\s*(\S+)\s*$", line)
        if not m:
            continue
        indent, eid = len(m.group(1)), m.group(2)
        name = None
        for j in range(i + 1, min(i + 12, len(lines))):
            m2 = re.match(r"^\s+name:\s*['\"]?([^'\"]+)['\"]?\s*$", lines[j])
            if m2:
                name = m2.group(1).strip()
                break
            if re.match(r"^\s*-\s", lines[j]) and len(lines[j]) - len(lines[j].lstrip()) <= indent:
                break
        if name:
            out.append((eid, RENAME.get(name, name)))
    return out


def config_keys_for_plugin(text: str, plugin: str) -> set[str]:
    """该插件条目块内的 config 键集合（用于验证 config 键改名没漏）。"""
    lines = text.splitlines()
    keys: set[str] = set()
    starts = [i for i, l in enumerate(lines) if re.match(r"^\s*- id:\s*\S", l)]
    for n, s in enumerate(starts):
        e = starts[n + 1] if n + 1 < len(starts) else len(lines)
        block = lines[s:e]
        pkg = None
        for l in block:
            m = re.match(r"^\s+name:\s*['\"]?([^'\"]+)['\"]?\s*$", l)
            if m:
                pkg = m.group(1).strip()
                break
        if pkg != plugin:
            continue
        in_cfg = False
        for l in block:
            if re.match(r"^\s+config:\s*$", l):
                in_cfg = True
                continue
            if in_cfg:
                m = re.match(r"^(\s+)([A-Za-z_][\w-]*):", l)
                if m:
                    keys.add(m.group(2))
    return keys


def main() -> int:
    ap = _UP()
    ap.add_argument("--url", default="http://127.0.0.1:3099")
    ap.add_argument("--token", required=True)
    ap.add_argument("--old", default=str(Path.home() / ".dsh" / ".agent-presets"))
    ap.add_argument("--only", default="")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    old_root = Path(args.old)
    ids = sorted(p.name for p in old_root.iterdir() if (p / "agent.cordis.yml").is_file())
    if args.only:
        ids = [i for i in ids if i in {x.strip() for x in args.only.split(",")}]

    bad = 0
    for pid in ids:
        old_text = (old_root / pid / "agent.cordis.yml").read_text(encoding="utf-8")
        try:
            doc = rpc(args.url, args.token, "agentPresets/read", {"agentPreset": pid})
        except Exception as e:
            print(f"❌ {pid}: 读取失败 {e}")
            bad += 1
            continue
        new_text = (doc or {}).get("content", "")

        old_m = mounts_from_text(old_text)
        new_m = mounts_from_text(new_text)
        missing = [x for x in old_m if x not in new_m]
        added = [x for x in new_m if x not in old_m]
        # persona config 键：旧text → 新prefix 必须已改
        old_keys = config_keys_for_plugin(old_text, "@deepseek-ai/dsh-persona")
        new_keys = config_keys_for_plugin(new_text, "@deepseek-ai/dsh-persona")
        key_issue = ("text" in new_keys) or ("prefix" not in new_keys) if "text" in old_keys else False

        status = "OK " if not (missing or added or key_issue) else "差异"
        if not args.quiet or missing or added or key_issue:
            print(f"{status} {pid:<32} 旧 {len(old_m)} 挂载 → 新 {len(new_m)}"
                  + (f"  缺失 {[m[1] for m in missing]}" if missing else "")
                  + (f"  多出 {[m[1] for m in added]}" if added else "")
                  + ("  persona 键未迁移" if key_issue else ""))
        if missing or added or key_issue:
            bad += 1

    print()
    print(f"校验 {len(ids)} 个预设：{'✅ 全部一致' if bad == 0 else f'❌ {bad} 个有差异'}")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
