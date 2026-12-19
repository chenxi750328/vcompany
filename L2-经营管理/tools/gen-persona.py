#!/usr/bin/env python3
"""tools/gen-persona.py — 由编制表 + L1 + L2 基线/项目附加 生成各席 persona

真源（全部只读，除 config/personas 输出）：
  reports/smartag-roster.json                     编制（席位/角色/能力）
  config/dispatch/roster.json                     派单视图（capabilities）
  config/dispatch/roster-overrides.json           总裁裁定覆盖层（aliases / orgRole）
  /home/cx/vcompany/data/ag-identity-registry.json  VC 身份注册表（orgRole / default tier）
  /home/cx/smartag/data/ag-capability-registry.json 路由表（仅取 default_tier，不作身份）
  data/<ag>/AGENTS.md                             L1 身份文件（存在性检查）
  /home/cx/vcompany/docs/04-ops/roles/<岗位>.md     L2 岗位基线（只读引用，不复制）
  config/roles/<岗位>.md                           L2 项目附加（本项目可迭代）
  ~/dsh-bundles/vcompany-*/cordis.patch.yml       persona 首行（AG ID + 显示名）

产物：
  config/personas/<ag>.md        每席完整 persona（禁止手改，重新生成覆盖）

用法：
  python3 tools/gen-persona.py                # 生成 config/personas/*.md
  python3 tools/gen-persona.py --check        # 只比对，不写（CI 用）
  python3 tools/gen-persona.py --only chenfangsi
"""
import glob
import json
import os
import re
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = "/home/cx/dptest"
BUNDLES = "/home/cx/dsh-bundles"
VC_REG = "/home/cx/vcompany/data/ag-identity-registry.json"
VC_MEMBERS = "/home/cx/vcompany/data/team-members.json"
ROSTER = os.path.join(BASE, "config/dispatch/roster.json")
OVERRIDES = os.path.join(BASE, "config/dispatch/roster-overrides.json")
ROLES_DIR = os.path.join(BASE, "config/roles")
OUT_DIR = os.path.join(BASE, "config/personas")

ROLE_DOC = {
    "arch": "架构师.md", "syseng": "系统工程师.md", "req": "系统工程师.md",
    "dev": "开发.md", "test": "测试.md", "qa": "QA.md", "audit": "QA.md",
    "ccb": "CCB.md", "ccb_chair": "CCB.md", "pl": "PL.md",
    "po": "PO.md", "pm_po": "PO.md", "vp": "副总裁.md",
    "market": "市场.md", "ops": "环境维护.md", "probe": "运维探针.md",
}
L4_TPL = {
    "arch": "PROMPT_WO-DESIGN-TR1-架构师.md",
    "syseng": "PROMPT_WO-REQ-TR1-分析.md",
    "req": "PROMPT_WO-REQ-TR1-分析.md",
    "dev": "PROMPT_WO-DEV-*.md",
    "test": "PROMPT_TASK-测试.md",
    "qa": "PROMPT_TASK-测试.md",
    "audit": "PROMPT_TASK-测试.md",
    "ccb": "PROMPT_TASK-CCB.md",
    "ccb_chair": "PROMPT_TASK-CCB.md",
    "pl": "PROMPT_WO-ACCEPT-VP-岗位验收.md",
    "po": "PROMPT_WO-ACCEPT-VP-岗位验收.md",
    "ops": "PROMPT_TASK-巡检.md",
    "probe": "PROMPT_TASK-探针.md",
    "market": "PROMPT_TASK-市场洞察.md",
}
# 岗位 → config/roles 项目附加文件名
ROLE_OVERLAY = {
    "arch": "架构师.md", "syseng": "系统工程师.md", "req": "系统工程师.md",
    "dev": "开发.md", "test": "测试.md", "qa": "QA.md", "audit": "QA.md",
}


def jload(path, default):
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return default


def load_presets():
    out = {}
    for d in glob.glob(os.path.join(BUNDLES, "vcompany-*")):
        f = os.path.join(d, "cordis.patch.yml")
        if not os.path.exists(f):
            continue
        text = open(f, encoding="utf-8", errors="replace").read()
        m = re.search(r"你是 vcompany 的 AG「([^」]+)」（AG ID: ([\w-]+)）", text)
        if m:
            out[m.group(2)] = {"display": m.group(1), "bundle": os.path.basename(d)}
    return out


def overlay_for(seat):
    """读 config/roles/<岗位>.md 正文（去掉标题与变更记录的噪声）。"""
    name = ROLE_OVERLAY.get(seat)
    if not name:
        return None, None
    path = os.path.join(ROLES_DIR, name)
    if not os.path.exists(path):
        return name, None
    text = open(path, encoding="utf-8").read()
    # 骨架未填写（仍含「待填」占位）→ 视为"无项目附加"
    if "（待填）" in text:
        return name, None
    keep = []
    for ln in text.split("\n"):
        t = ln.strip()
        if not t or t.startswith(">") or t.startswith("# ") or t.startswith("## "):
            continue
        if t.startswith("|") and ("---" in t or "待填" in t):
            continue
        if t.startswith("（") and ("例：" in t or "待填" in t):
            continue
        if "（待填）" in t or "本文件新建" in t:
            continue
        keep.append(t)
    body = "\n".join(keep).strip()
    return name, (body or None)


def render(ag, display, seat, caps, tier, l1_ok, role_doc, l4, overlay_name, overlay_body, l1_rel=None):
    """persona 只保留稳定元信息；L1/L2/规则全部由 l1l2-live 动态注入。"""
    lines = [
        f"你是 vcompany 的 AG「{display}」（AG ID: {ag}）——一个由 {{{{model}}}} 驱动的代理，工作目录 {{{{cwd}}}}。",
        "",
        f"【岗位】{seat or '未登记'}",
        "",
        "【L1 身份 / L2 基线 / L2 项目附加 / 通用规则】由 l1l2-live 插件按真源每请求注入：",
        f"      L1  data/{ag}/AGENTS.md（缺则回落 vcompany 同名文件）",
        f"      L2  vcompany docs/04-ops/roles/{role_doc} + config/roles/{overlay_name or '（无）'}",
        "      规则 config/rules/ag-rules.md",
        "      改上述任一文件 → 下一次请求生效，无需重新生成 persona、无需重启 DSH。",
        "",
        "【L3 项目责任】data/projects/<projectId>/project-norms.json + roster.json（L1 不写 projectId）",
        f"【L4 本工单】vcompany docs/templates/{l4}",
        "【绑定 · 执行者可读】data/projects/<projectId>/tasks/ ｜ 共享认知 reports/claims.jsonl",
    ]
    return "\n".join(lines) + "\n"


def build(only=None):
    presets = load_presets()
    roster = {a["id"]: a for a in jload(ROSTER, {"ags": []})["ags"]}
    overrides = jload(OVERRIDES, {})
    aliases = overrides.get("aliases", {})
    role_override = {k: v["value"] for k, v in overrides.get("orgRole", {}).items()}
    vc = {}
    for a in jload(VC_REG, {}).get("agents", []):
        mid = a.get("memberId", "")
        ag = mid[3:] if mid.startswith("ag-") else mid
        vc[ag] = a
    # VC 成员表（team-members.json）：岗位的第四级来源（override > roster > identity-registry > team-members）
    tmembers = {}
    _tm = jload(VC_MEMBERS, {})
    for m in (_tm if isinstance(_tm, list) else (_tm.get("members") or [])):
        mid = m.get("memberId", "")
        tmembers[mid[3:] if mid.startswith("ag-") else mid] = m

    out = {}
    for raw_id, meta in presets.items():
        ag = aliases.get(raw_id, raw_id)
        if only and ag != only:
            continue
        if ag in out:
            continue
        r, v = roster.get(ag, {}), vc.get(ag, {})
        seat = (role_override.get(ag) or r.get("seat") or v.get("orgRole")
                or (tmembers.get(ag) or {}).get("orgRole") or "")
        caps = ",".join(r.get("capabilities") or [])
        tier = v.get("default_tier") or ""
        l1_rel = f"data/{ag}/AGENTS.md"
        if ag == "chenfangzhu-arch":
            l1_rel = "vcompany:data/chenfangzhu/AGENTS.md"
            l1_ok = os.path.exists("/home/cx/vcompany/data/chenfangzhu/AGENTS.md")
        else:
            l1_ok = os.path.exists(os.path.join(BASE, l1_rel))
        role_doc = ROLE_DOC.get(seat, "执行器.md")
        l4 = L4_TPL.get(seat, "（按工单类型选 PROMPT_WO-*）")
        ov_name, ov_body = overlay_for(seat)
        out[ag] = render(ag, meta["display"], seat, caps, tier, l1_ok, role_doc, l4, ov_name, ov_body, l1_rel)
    return out


def main():
    ap = _UP()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--only", default=None)
    args = ap.parse_args()
    docs = build(args.only)
    if args.check:
        bad = []
        for ag, text in docs.items():
            p = os.path.join(OUT_DIR, f"{ag}.md")
            if not os.path.exists(p) or open(p, encoding="utf-8").read() != text:
                bad.append(ag)
        if bad:
            print("DIFF: 生成物与真源不一致 →", ", ".join(bad))
            return 1
        print("OK: 所有 persona 与真源一致（%d 份）" % len(docs))
        return 0
    os.makedirs(OUT_DIR, exist_ok=True)
    for ag, text in docs.items():
        open(os.path.join(OUT_DIR, f"{ag}.md"), "w", encoding="utf-8").write(text)
    print("已生成 %d 份 → %s" % (len(docs), OUT_DIR))
    for ag in sorted(docs):
        print("   ", ag)
    return 0


if __name__ == "__main__":
    sys.exit(main())
