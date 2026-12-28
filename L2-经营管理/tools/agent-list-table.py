#!/usr/bin/env python3
"""AGENT LIST 编制表落格（总裁缺口①）。

规则：每席 → AGNET L1后端 / L2角色 / L3项目 / L4任务 → 档位模型 → token成本来源，
字段直接读 SmartAG/AGNET 编制真源，不重算路由；真源缺某层就显式标「未登记（原因）」，不编造、不跨席套用。

真源：

- /home/cx/smartag/data/ag-capability-registry.json（席位、capability、default_tier、old_model、route_hint、file）
- 各席 agent 文件（registry file 字段，多为 /home/cx/.cursor/agents/<seat>.md）：
  生成类文件含「> **L2 职权** → ...」「> **L3 本项目** → ...」「> **L4 任务** → ...」指针；
  非生成类（code-reviewer / kimi-writer / vp-secretary 等）用 frontmatter description 作 L2。
- /home/cx/dptest/reports/seat-map.json（去重口径：59条→35唯一 ag id；镜像工位不算新席）
- /home/cx/dptest/config/agnet/chenxiaojiu.agnet.yaml（仅 chenxiaojiu 席的 L2 身份 / L3 项目责任）
- /home/cx/dptest/config/agnet/clones.json（仅 chenxiaojiu 席的分身 L4 任务）

成本来源口径（总裁定案，复算 2026-10-09）：探针/复算→本地零成本；短文本→本地 flash；
复杂推理→Cursor 订阅高级档；DeepSeek v4-pro 现金成本太贵，高级档不走 DeepSeek；
cursor-brg(45201) 不可用（backend-policy）。本脚本只读取真源字段，不做任何路由决策。

L1 健康列：对本机后端发 GET /v1/models（ollama 用 /api/tags），1s 超时，每次运行实测一次；
deepseek 是外部现金 API，不探测，标「未实测」。

补丁 2026-10-18 v2（总裁反馈「AGENTLIST 没有展现 L1到L4」）：
v1 错误口径 = 注册表席位名 join clones.json 的 clone_id（两集合不相交）⇒ 大量「未登记」，
且把 chenxiaojiu 的 L3 套到全部 35 席。v2 改为逐席解析自己的 agent 文件 L2/L3/L4 指针；
clones.json 只属于 chenxiaojiu 席。输出 reports/agent-list.csv + reports/agent-list.md。
署名元数据（缺口②机制示范）：每行带 produced_by_seat / model / ts / session_id。
"""

import csv
import json
import os
import re
import urllib.request
from datetime import datetime, timedelta, timezone

REG = "/home/cx/smartag/data/ag-capability-registry.json"
SEATMAP = "/home/cx/dptest/reports/seat-map.json"
AGNET = "/home/cx/dptest/config/agnet/chenxiaojiu.agnet.yaml"
CLONES = "/home/cx/dptest/config/agnet/clones.json"
OUT_CSV = "/home/cx/dptest/reports/agent-list.csv"
OUT_MD = "/home/cx/dptest/reports/agent-list.md"

# 成本来源：仅从 registry route_hint 出现的 token 推导（不重算路由）。
COST = {
    "strata": "本地 Strata（零现金）",
    "ollama": "本地 Ollama（零现金）",
    "cursor-sdk": "Cursor 订阅（SDK）",
    "cursor-cli": "Cursor CLI（订阅内）",
    "cursor-brg": "Cursor Bridge（订阅内·实测不可用）",
    "deepseek": "DeepSeek 现金 API（仅兜底）",
}

# 本机后端健康探测点（L1 实测列）。deepseek 外部 API 不探测。
BACKEND_PROBE = {
    "strata": "http://127.0.0.1:8080/v1/models",
    "ollama": "http://127.0.0.1:11434/api/tags",
    "cursor-cli": "http://127.0.0.1:45200/v1/models",
    "cursor-sdk": "http://127.0.0.1:45202/v1/models",
    "cursor-brg": "http://127.0.0.1:45201/v1/models",
}

# route_hint token → 后端名（顺序敏感：cursor-sdk 先于 cursor）
HINT_TOKENS = [
    ("cursor-sdk", "cursor-sdk"),
    ("cursor-bridge", "cursor-brg"),
    ("cursor-brg", "cursor-brg"),
    ("cursor-cli", "cursor-cli"),
    ("deepseek", "deepseek"),
    ("strata", "strata"),
    ("ollama", "ollama"),
]

PAT_L2 = re.compile(r"L2 职权\*\*\s*→\s*(.+)")
PAT_L3 = re.compile(r"L3 本项目\*\*\s*→\s*(.+)")
PAT_L4 = re.compile(r"L4 任务\*\*\s*→\s*(.+)")
PAT_H1 = re.compile(r"^#\s+(.+?)(?:（L1 身份）|\(L1 身份\))?\s*$", re.M)
PAT_DESC = re.compile(r"^description:\s*(.+)$", re.M)
PAT_PROJ = re.compile(r"data/projects/([^/\s]+)")
PAT_ROLEFILE = re.compile(r"roles/([^/\s\)]+?)\.md")


def load_yaml(path):
    try:
        import yaml
        return yaml.safe_load(open(path, encoding="utf-8")) or {}
    except Exception:
        return {}


def probe_backends():
    """每个本机后端实测一次（1s 超时），返回 {name: (ok, models_n)}。"""
    out = {}
    for name, url in BACKEND_PROBE.items():
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "agent-list-probe"})
            with urllib.request.urlopen(req, timeout=1) as r:
                data = json.loads(r.read().decode("utf-8", "replace"))
            models = data.get("data") or data.get("models") or []
            out[name] = (True, len(models))
        except Exception:
            out[name] = (False, 0)
    return out


def cost_of(hint: str) -> str:
    h = (hint or "").lower()
    parts = []
    for tok, label in COST.items():
        if tok in h and label not in parts:
            parts.append(label)
    return " ｜ ".join(parts) if parts else (hint or "未登记")


# BRG不可达 ⇒ 改走 CS-SDK（总裁 2026-10-21 指令）。真源 registry route_hint 不改，渲染层做映射。
BRG_FALLBACK_TO = "cursor-sdk"


def l1_from_hint(hint: str, health):
    """route_hint → L1 后端名(模型)✅/❌。只列真源 hint 里出现的后端。"""
    h = (hint or "").lower()
    if not h:
        return "未登记（registry 无 route_hint）"
    parts = []
    # 保留 hint 里的模型片段：backend/model 形式
    for seg in re.split(r"[|｜,，]", hint):
        seg = seg.strip()
        sl = seg.lower()
        for tok, name in HINT_TOKENS:
            if tok in sl:
                model = ""
                if "/" in seg:
                    model = seg.split("/", 1)[1].strip()
                if name == "cursor-brg":  # BRG不可达 ⇒改走 CS-SDK（总裁 2026-10-21指令）。真源 route_hint不改，渲染层映射；不伪造未实测的模型数。
                    fb_ok, fb_n = health.get(BRG_FALLBACK_TO, (False, 0))
                    parts.append("%s→%s(%s)%s" % (name, BRG_FALLBACK_TO, model or "", ("✅%d模型(CS-SDK实测)" % fb_n) if fb_ok else "❌不可达且CS-SDK不可达"))
                    break
                elif name in BACKEND_PROBE:
                    ok, n = health.get(name, (False, 0))
                    mark = "✅%d模型" % n if ok else "❌不可达"
                else:
                    mark = "未实测（外部API）"
                item = name + ("(%s)" % model if model else "") + mark
                if not any(p.startswith(name + "(") or p.startswith(name + "✅") or p.startswith(name + "❌") or p.startswith(name + "未") for p in parts):
                    parts.append(item)
                break
    return " ｜ ".join(parts) if parts else "未登记（route_hint 未命中已知后端）"


def parse_agent_file(path):
    """从 agent .md 解析 L2/L3/L4 指针；返回 dict（缺层为 ''）。"""
    try:
        txt = open(path, encoding="utf-8", errors="replace").read()
    except Exception:
        return {"l2": "", "l3": "", "l4": "", "exists": False}
    l2 = l3 = l4 = ""
    m = PAT_L2.search(txt)
    if m:
        ptr = m.group(1).strip()
        rf = PAT_ROLEFILE.search(ptr)
        role = rf.group(1) if rf else ptr[:40]
        h1 = PAT_H1.search(txt)
        who = ""
        if h1:
            who = re.sub(r"（L1 身份）|\(L1 身份\)", "", h1.group(1)).strip()
        l2 = ("%s（roles/%s.md）" % (who, role)) if who else role
    else:
        md = PAT_DESC.search(txt)
        if md:
            desc = md.group(1).strip()
            l2 = re.split(r"[。；;]", desc)[0][:60]
    m = PAT_L3.search(txt)
    if m:
        ptr = m.group(1).strip()
        pj = PAT_PROJ.search(ptr)
        l3 = ("%s（roster 注入）" % pj.group(1)) if pj else ptr[:60]
    m = PAT_L4.search(txt)
    if m:
        ptr = m.group(1).strip()
        l4 = os.path.basename(ptr.split()[0].strip("`）)"))
    return {"l2": l2, "l3": l3, "l4": l4, "exists": True}


def chenxiaojiu_layers(agnet, clones):
    """chenxiaojiu 席：L2/L3 来自 AGNET yaml，L4 来自 clones.json 分身任务。"""
    ident = (agnet.get("L2_role") or {}).get("identity") or {}
    l2 = ident.get("org_seat") or ""
    l3 = (agnet.get("L3_project_responsibility") or {}).get("primary_role") or ""
    l4s = []
    for c in clones:
        cid = c.get("clone_id") or "?"
        for t in (c.get("l4_tasks") or []):
            if isinstance(t, dict) and t.get("id"):
                l4s.append("%s:%s" % (cid, t["id"]))
    return l2, l3, "; ".join(l4s), len(l4s)


def main():
    reg = json.load(open(REG, encoding="utf-8"))
    seen = {}
    for x in reg:
        seen.setdefault(x["ag"], x)

    agnet = load_yaml(AGNET)
    try:
        clones = json.load(open(CLONES, encoding="utf-8")).get("clones", [])
    except Exception:
        clones = []

    health = probe_backends()
    ts = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")
    rows = []
    for a, v in sorted(seen.items()):
        hint = v.get("route_hint") or ""
        l1 = l1_from_hint(hint, health)
        if a == "chenxiaojiu":
            l2, l3, l4s, l4n = chenxiaojiu_layers(agnet, clones)
            l2 = l2 or "未登记（agnet.yaml 无 L2 identity）"
            l3 = l3 or "未登记（agnet.yaml 无 L3）"
            l4 = l4s or "未登记（clones.json 无 L4 任务）"
        else:
            info = parse_agent_file(v.get("file") or "")
            if not info["exists"]:
                l2 = "未登记（无 agent 文件）"
                l3 = "未登记（无 agent 文件）"
                l4 = "未登记（无 agent 文件）"
                l4n = 0
            else:
                l2 = info["l2"] or "未登记（agent 文件无 L2 指针/description）"
                l3 = info["l3"] or "未登记（agent 文件无 L3 指针）"
                l4 = info["l4"] or "未登记（agent 文件无 L4 指针）"
                l4n = 1 if info["l4"] else 0
        rows.append({
            "seat": a,
            "capability": v.get("capability") or "",
            "tier": v.get("default_tier") or "",
            "model_field": v.get("old_model") or v.get("model") or "",
            "route_hint_field": hint,
            "token_cost_source": cost_of(hint),
            "l1_backends": l1,
            "l2_role": l2,
            "l3_project": l3,
            "l4_tasks": l4,
            "l4_tasks_count": l4n,
            "produced_by_seat": "chenxiaojiu (VP/编制整理席)",
            "produced_by_model": "kimi-k3（Cursor SDK 会话内执行落格脚本；表内容来自真源字段）",
            "ts": ts,
            "session_id": "cursor-sdk-2026-10-18",
        })

    with open(OUT_CSV, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    md = ["# AGENT LIST 编制表（席位 → AGNET L1-L4 → 档位模型 → token成本来源）", "",
          "> 真源读取，不重算路由。生成时间 %s。生成席：chenxiaojiu（VP）。" % ts,
          "> 去重口径（seat-map.json 复算 2026-10-12）：注册表 %s 条 → %s 唯一 ag id；镜像工位不算新席。" % (len(reg), len(seen)),
          "> L1：registry route_hint → 后端名 + 本机 GET /v1/models 实测（✅/❌）；deepseek 外部 API 未实测。",
          "> L2/L3/L4：逐席解析自己的 agent 文件指针（registry file 字段）；chenxiaojiu 席用 agnet.yaml + clones.json；缺层显式标「未登记（原因）」。",
          "", "| 席位 | capability | 档位 | 模型字段（真源原值） | route_hint（真源原值） | token成本来源 | L1后端（实测） | L2角色 | L3项目 | L4任务数 | L4任务 |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        md.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            r["seat"], r["capability"], r["tier"], r["model_field"], r["route_hint_field"],
            r["token_cost_source"], r["l1_backends"], r["l2_role"], r["l3_project"],
            r["l4_tasks_count"], r["l4_tasks"]))
    md += ["", "## 待总裁定案项（缺口①收尾依赖 RUL-20261015-4）",
           "- token成本来源按树状还是供应商双轨：见 pending-rulings.json RUL-4。",
           "- cursor-brg 席位是否全部剔除：backend-policy 已标不可用，需总裁追认后写进唯一 gate。"]
    open(OUT_MD, "w", encoding="utf-8").write("\n".join(md) + "\n")
    print("wrote", OUT_CSV, OUT_MD, "rows:", len(rows))
    miss_l1 = sum(1 for r in rows if r["l1_backends"].startswith("未登记"))
    miss_l2 = sum(1 for r in rows if r["l2_role"].startswith("未登记"))
    miss_l3 = sum(1 for r in rows if r["l3_project"].startswith("未登记"))
    miss_l4 = sum(1 for r in rows if r["l4_tasks"].startswith("未登记"))
    print("未登记统计 L1=%d L2=%d L3=%d L4=%d / %d" % (miss_l1, miss_l2, miss_l3, miss_l4, len(rows)))


if __name__ == "__main__":
    main()
