#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""projmap.py —— 「这张卡属于哪个项目 / 哪个虚拟项目」的唯一判定器。

总裁 2026-12-04 11:26：
  「1）. 总裁待裁决项，按照项目和虚拟项目分个类显示」
  「最终需求和业务执行的链接点是项目和FT WORKFLOW」

口径（三层，逐层降级，**每层来源都写在卡的 proj_basis 里，可核**）：

```
L1 编排实例归属（最硬）：data/flow/flow-members.jsonl 末行胜 → flows.jsonl 的 project 字段
     · project 值命中 projects.json 的 id          → 真项目
     · project 值属于 GOV/OPS/PLATFORM 或 FLW-SYS-/FLW-VFT- → 虚拟项目（按族再分）
L2 项目线索（其次）：卡 id / task_id 前缀或正文里出现项目名（smartag / jianghu / neuromorphic / DSH）
     · 只在**明确出现**时用，不靠猜
L3 族关键词（再次）：复用 tools/flow-virtual-cluster.py 的 FAMILIES 表（同一份表，不复制第二份）
     · 命中即记虚拟项目族，并落命中的关键词（读者能看出不是瞎归的）
L4 兜底：未归类 —— **显示出来，不隐藏**（隐藏 = 让人以为已经分完了）
```

真源：
  reviews-site/data/projects.json      真项目表（id/name/owner）
  data/flow/flows.jsonl                流程实例（project 字段）
  data/flow/flow-members.jsonl         卡↔实例归属（append-only，末行胜）
  tools/flow-virtual-cluster.py        FAMILIES / NON_BIZ_FLOWS（唯一一份族表）
"""
from __future__ import annotations

import importlib.util
import json
import os

ROOT = "/home/cx/dptest"
DATA = os.path.join(ROOT, "reviews-site/data")
FLOWS = os.path.join(ROOT, "data/flow/flows.jsonl")
MEMBERS = os.path.join(ROOT, "data/flow/flow-members.jsonl")
PROJECTS = os.path.join(DATA, "projects.json")
FAMILY_TOOL = os.path.join(ROOT, "tools/flow-virtual-cluster.py")

# 流程实例 project 字段 → 虚拟项目组的映射（GOV 治理 / OPS 运维 / PLATFORM 平台自身）
VIRTUAL_PROJECTS = {
    "GOV": ("vproj-gov", "虚拟项目·治理（GOV）"),
    "OPS": ("vproj-ops", "虚拟项目·运维（OPS）"),
    # PLATFORM 已不再是虚拟项目：vcompany 平台已于 2026-12-04 成为真实项目（见 PROJECT_ALIAS），
    # 这里删掉它，否则真实项目会被虚拟壳抢走一半卡（同一件事两个组 = 拆分即谎报）。
}

# 流程实例 project 值 → projects.json 的 id 别名（同一件事的不同写法，必须归一，
# 否则会同时出现「DSH 基础设施 34 张」和「DSH-INFRA 4 张」两个组 —— 拆分即谎报）
PROJECT_ALIAS = {
    # 总裁 2026-12-04：DSH 基础设施并入 vcompany 项目（DSH 是 vc 支持的基础平台之一）⇒
    # 两个旧写法都归一到 vcompany，否则会同时出现「vcompany 平台 34 张」和「DSH 基础设施 4 张」两组
    "DSH-INFRA": "vcompany", "dsh-infra": "vcompany", "DSH-INFRA ": "vcompany",
    "PLATFORM": "vcompany",
    "smartag-cog": "smartag", "smartag": "smartag",
    "F-INF-06": "smartag", "STEP0": "smartag",
}

# 族关键词里**必须排除**的族：
#   RULING（「裁决与请示流转」）—— 本页所有卡都是待裁卡，标题必含「裁/DEC/签」，
#   拿它做归类等于「所有卡都归到同一族」，还看着像分好了（实测 159/235 全落这一族）。
#   待裁卡的归类要看**内容属于什么**（门禁/台账/身份/会话…），不是「它是一条裁决」。
FAMILY_EXCLUDE = {"RULING"}

# 正文线索 → 虚拟项目（明确词才算；不做模糊推断）
HINT_RULES = [
    (("dsh", "3081", "注入件", "会话堆", "会话"), ("project", "vcompany", "卡内含 DSH/会话 线索（DSH 属 vcompany 平台的基础平台）")),
    (("27b", "gpu", "带宽", "ollama", "端口", "systemd", "磁盘"), ("virtual", "vproj-ops", "卡内含硬件/环境线索（GPU·27B·端口）")),
]

_CACHE = {"key": None, "data": None}


def _families():
    """族表从 tools/flow-virtual-cluster.py 取，**不复制第二份**（复制必然漂移）。"""
    try:
        spec = importlib.util.spec_from_file_location("flow_virtual_cluster", FAMILY_TOOL)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)          # 该文件把动作放在 main() 里，import 无副作用
        return list(getattr(m, "FAMILIES", [])), tuple(getattr(m, "NON_BIZ_FLOWS", ()))
    except Exception:
        return [], ()


def _read_jsonl(path):
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    out.append(json.loads(ln))
                except Exception:
                    continue
    except Exception:
        pass
    return out


def load():
    """读真源（按 mtime 记忆化；台账 append 后 mtime 变 ⇒ 自动重载）。"""
    try:
        key = tuple(os.path.getmtime(p) for p in (FLOWS, MEMBERS, PROJECTS) if os.path.exists(p))
    except Exception:
        key = None
    if _CACHE["key"] == key and _CACHE["data"] is not None:
        return _CACHE["data"]

    projects = []
    try:
        projects = json.load(open(PROJECTS, encoding="utf-8")).get("projects") or []
    except Exception:
        projects = []
    pmap = {p.get("id"): p for p in projects if p.get("id")}

    flows = {}
    for r in _read_jsonl(FLOWS):
        flows[r.get("flow_id")] = r
    member = {}
    for r in _read_jsonl(MEMBERS):          # append-only，末行胜
        fid = r.get("flow_id")
        member[r.get("task_id")] = None if r.get("action") == "unlink" else fid

    fam, non_biz = _families()
    data = {"projects": projects, "pmap": pmap, "flows": flows,
            "member": member, "families": fam, "non_biz": non_biz}
    _CACHE.update(key=key, data=data)
    return data


def _project_node(pid, name, note=""):
    return {"kind": "project", "id": pid, "name": name, "note": note}


def _virtual_node(pid, name, note=""):
    return {"kind": "virtual", "id": pid, "name": name, "note": note}


def classify(item):
    """给一张卡判项目/虚拟项目。返回 {kind,id,name,basis}（basis 说明凭什么这么归）。"""
    d = load()
    tid = str(item.get("task_id") or item.get("id") or "").strip()
    text = "%s %s" % (item.get("title") or "", item.get("note") or "")

    # ---------- L1 编排实例归属 ----------
    fid = d["member"].get(tid) or d["member"].get(item.get("id"))
    fl = d["flows"].get(fid) if fid else None
    if fl:
        pv = str(fl.get("project") or "").strip()
        if pv in VIRTUAL_PROJECTS or (fl.get("flow_id") or "").startswith(("FLW-SYS-", "FLW-VFT-")) \
                or pv in d["non_biz"]:
            vp = VIRTUAL_PROJECTS.get(pv)
            if vp:
                return dict(_virtual_node(vp[0], vp[1]), basis="实例 %s（project=%s）" % (fid, pv))
            return dict(_virtual_node("vproj-gov", "虚拟项目·治理（GOV）"),
                        basis="实例 %s 属非业务流 %s" % (fid, fid))
        pv = PROJECT_ALIAS.get(pv, pv)
        if pv in d["pmap"]:
            return dict(_project_node(pv, d["pmap"][pv].get("name") or pv),
                        basis="实例 %s（project=%s）" % (fid, pv))
        if pv:
            # 项目表里没有这个 project 值 —— 照样成组，但注明「未在项目表登记」
            return dict(_project_node("proj-" + pv.lower(), pv, note="项目表未登记"),
                        basis="实例 %s（project=%s，projects.json 无此 id）" % (fid, pv))

    # ---------- L2 项目线索（卡里明确出现才算） ----------
    low = ("%s %s" % (tid, text)).lower()
    for pid, p in d["pmap"].items():
        if pid.lower() in low:
            return dict(_project_node(pid, p.get("name") or pid), basis="卡内含项目标识「%s」" % pid)
    for words, (kind, pid, basis) in HINT_RULES:
        if any(w in low for w in words):
            if kind == "project" and pid in d["pmap"]:
                return dict(_project_node(pid, d["pmap"][pid].get("name") or pid), basis=basis)
            if kind == "virtual":
                nm = {"vproj-ops": "虚拟项目·运维（OPS）"}.get(pid, pid)
                return dict(_virtual_node(pid, nm), basis=basis)

    # ---------- L3 族关键词（虚拟项目族） ----------
    cat = str(item.get("category") or "")
    for slug, name, kws in d["families"]:
        if slug in FAMILY_EXCLUDE:
            continue
        hits = [k for k in kws if k in text or k in cat]
        if hits:
            return dict(_virtual_node("vproj-gov-" + slug.lower(), "虚拟项目·" + name),
                        basis="命中族关键词 %s" % "、".join(hits[:3]))

    # ---------- L4 兜底（显示未归类，不隐藏） ----------
    return dict(_virtual_node("vproj-gov-other", "虚拟项目·治理（其他）"),
                basis="无实例归属、无项目标识、无一族关键词（按治理类兜底，不隐藏）")


def summarize(items):
    """按 项目 / 虚拟项目 汇总计数（顺序固定：真项目按项目表顺序 → 虚拟 → 未归类）。"""
    d = load()
    buckets = {}
    for it in items:
        p = it.get("proj") or classify(it)
        k = (p["kind"], p["id"])
        b = buckets.setdefault(k, {"kind": p["kind"], "id": p["id"], "name": p["name"],
                                   "note": p.get("note", ""), "count": 0})
        b["count"] += 1
    order = {pid: i for i, pid in enumerate(d["pmap"])}
    rows = list(buckets.values())
    rows.sort(key=lambda b: (0 if b["kind"] == "project" else 1,
                             order.get(b["id"], 99), -b["count"], b["name"]))
    return rows


def attach(items):
    """就地给每张卡挂 proj 字段，并返回汇总。"""
    for it in items:
        it["proj"] = classify(it)
    return summarize(items)


if __name__ == "__main__":
    import sys
    src = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8300/api/president-todo?lite=1"
    if src.startswith("http"):
        import urllib.request
        data = json.load(urllib.request.urlopen(src))
        items = data.get("president_items") or []
    else:
        items = json.load(open(src, encoding="utf-8")).get("president_items") or []
    rows = attach(items)
    print("待裁 %d 张 → %d 组" % (len(items), len(rows)))
    for b in rows:
        print("  %-8s %-30s %3d 张" % ("项目" if b["kind"] == "project" else "虚拟", b["name"], b["count"]))
    print("\n抽样（前 5 张的判定依据）：")
    for it in items[:5]:
        print("  %-16s → %-28s %s" % (it.get("id"), it["proj"]["name"], it["proj"]["basis"]))
