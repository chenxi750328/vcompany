#!/usr/bin/env python3
# tools/clone-preset.py — 从 AGNET 生成分身 preset bundle，让 DSH「新建会话 → 模式」里出现该分身
# 用法: python3 tools/clone-preset.py --clone DP [--install] [--list]
import datetime, json, os, shutil, subprocess, sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BUNDLES = "/home/cx/dsh-bundles"
PROFILE = "/home/cx/.dsh-02/profiles/web"
MANIFEST = "/home/cx/dsh-bundles/MANIFEST.json"
CLONES = "/home/cx/dptest/config/agnet/clones.json"

def persona_text(clone_id):
    r = subprocess.run(["python3", "/home/cx/dptest/tools/agnet-render-persona.py", "--clone", clone_id],
                       capture_output=True, text=True)
    return r.stdout.strip()

def build(clone):
    cid = clone["clone_id"]
    preset = "vcompany-chenxiaojiu-" + cid.lower()
    desc = "vcompany 分身「陈小九-%s」｜%s｜scope: %s｜后端: auto（任务 tier × 成本）" % (
        cid, clone.get("role", ""), ",".join(clone.get("scope", [])))
    persona = persona_text(cid) or "你是 vcompany 陈小九席位的分身 %s。" % cid
    indented = "\n".join((" " * 16 + line.strip()) if line.strip() else "" for line in persona.split("\n"))
    patch = """# AGNET 渲染的分身 preset '%s' — 真源 config/agnet/clones.json + chenxiaojiu.agnet.yaml
# 生成: tools/clone-preset.py %s  %s
- insert:
    - id: preset-%s
      name: '@deepseek-ai/dsh-agent-preset'
      config:
        id: %s
        name: 'vcompany·陈小九-%s (%s)'
        description: '%s'
        plugins:
          - id: persona
            name: '@deepseek-ai/dsh-persona'
            config:
              prefix: |-
%s
          - id: agent-instructions
            name: '@deepseek-ai/dsh-agent-instructions'
            config:
              maxBytes: 65536
""" % (preset, cid, datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M"),
       preset, preset, cid, cid.lower(), desc, indented)
    pkg = {"name": "@vcompany/dsh-preset-" + preset, "version": "1.0.0", "private": True,
           "type": "module", "description": desc,
           "dsh": {"bundle": {"patch": "./cordis.patch.yml"}}, "files": ["cordis.patch.yml"]}
    return preset, patch, pkg

def main():
    ap = _UP()
    ap.add_argument("--clone", help="clone_id")
    ap.add_argument("--install", action="store_true", help="写入 bundle 目录并安装到 web profile")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    d = json.load(open(CLONES, encoding="utf-8"))
    if args.list:
        for c in d["clones"]:
            installed = os.path.exists(os.path.join(PROFILE, "node_modules/@vcompany/dsh-preset-vcompany-chenxiaojiu-" + c["clone_id"].lower()))
            print("  ", c["clone_id"], "｜preset 已安装:", installed, "｜sid:", c.get("sid_current"))
        return 0
    clone = next((c for c in d["clones"] if c["clone_id"] == args.clone), None)
    if not clone:
        print("分身不存在:", args.clone, file=sys.stderr)
        return 1
    preset, patch, pkg = build(clone)
    if args.install:
        bd = os.path.join(BUNDLES, preset)
        os.makedirs(bd, exist_ok=True)
        open(os.path.join(bd, "cordis.patch.yml"), "w", encoding="utf-8").write(patch)
        json.dump(pkg, open(os.path.join(bd, "package.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        tgt = os.path.join(PROFILE, "node_modules/@vcompany", "dsh-preset-" + preset)
        os.makedirs(tgt, exist_ok=True)
        shutil.copy(os.path.join(bd, "cordis.patch.yml"), os.path.join(tgt, "cordis.patch.yml"))
        json.dump(pkg, open(os.path.join(tgt, "package.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        pj = os.path.join(PROFILE, "package.json")
        if os.path.exists(pj):
            pkg = json.load(open(pj, encoding="utf-8"))
            dep = "@vcompany/dsh-preset-" + preset
            if dep not in pkg.get("dependencies", {}):
                pkg.setdefault("dependencies", {})[dep] = "1.0.0"
            bundles = pkg.setdefault("dsh", {}).setdefault("profile", {}).setdefault("bundles", [])
            if dep not in bundles:
                bundles.append(dep)
                print("已加入 profile bundles:", dep)
                json.dump(pkg, open(pj, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
                print("已写入 profile 依赖:", dep)
        m = json.load(open(MANIFEST, encoding="utf-8"))
        if not any(p.get("id") == preset for p in m.get("presets", [])):
            m["presets"].append({"id": preset, "bundle": "@vcompany/dsh-preset-" + preset, "dir": bd,
                                 "name": "vcompany·陈小九-%s" % clone["clone_id"],
                                 "plugin_entries": 2, "renamed": 0, "key_renamed": 0,
                                 "text_rewritten": 0, "cfg_injected": 0,
                                 "generated_by": "tools/clone-preset.py"})
            json.dump(m, open(MANIFEST, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print("已生成并安装 preset:", preset)
        print("生效：重启 dsh-02-web 后，DSH「新建会话 → 模式」菜单出现该分身；选它新建会话即带该 persona")
    else:
        print(patch)
    return 0

if __name__ == "__main__":
    sys.exit(main())
