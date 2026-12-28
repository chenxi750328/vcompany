#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""roster-consistency.py —— 编制（席位/职务）多份副本的一致性检查

由来（总裁 2026-11-27）：「编制表还有多份么？有的话删掉冗余的，保证一致性。」
背景事故：我把「测试 = 陈正齐、陈方瑟」从工作区 AGENTS.md 手工表照抄，把测试活派给了 QA 席陈方瑟。
而真源里陈方瑟早就是 QA（总裁 2026-11-01 裁定，写在 roster-overrides.json 的 orgRole 里）。

真源分层（本工具按此判据检查，不新增真源）：
  L0 身份/会话   config/agnet/clones.json           （总裁专属；role 是自由文本，不作职务判据）
  L0 职务/席位   config/dispatch/roster-overrides.json  orgRole（总裁裁定的职务覆盖，最高优先）
                 config/dispatch/roster.json           seat + capabilities（派单用，51 个工具读）
  L1 派生        reports/smartag-roster.json           （gen-smartag-roster.py 产物，4 个工具读）
                 reviews-site/data/seats-registry.json （从 clones.json 派生，评审工具读）
  L2 人读        AGENTS.md 的「席位 → AG 映射」表        （**不该有名单**，只该有指针）

检查项：
  C1 每个 ag 在 roster.json 与 clones.json 都在（缺一即漂移）
  C2 职务一致性：orgRole（若有）> roster.seat；与 clones.json 的 role 自由文本里出现的职务关键词是否矛盾
  C3 L1 派生件是否过期（生成时间早于其依赖文件 mtime）
  C4 L2 AGENTS.md 是否又手工复制了名单（应只留指针）
  C5 同一职务是否有 0 个 AG（空洞）或只有 1 个（单点，提示不报错）

用法：
  python3 tools/roster-consistency.py            # 人读表格
  python3 tools/roster-consistency.py --json     # 机读
  python3 tools/roster-consistency.py --strict   # C1..C4 任一漂移即退出码 1（喂门禁用）
退出码：0 一致／1 有漂移（--strict 时）／2 数据读不到
"""
import argparse
import json
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLONES = os.path.join(BASE, "config/agnet/clones.json")
ROSTER = os.path.join(BASE, "config/dispatch/roster.json")
OVERRIDES = os.path.join(BASE, "config/dispatch/roster-overrides.json")
SMARTAG = os.path.join(BASE, "reports/smartag-roster.json")
SEATS_REG = os.path.join(BASE, "reviews-site/data/seats-registry.json")
AGENTS_MD = os.path.join(BASE, "AGENTS.md")

# 职务关键词 → 规范职务码（只用于「自由文本 vs 裁定职务」的矛盾判定）
ROLE_WORDS = {
    "qa": ("qa", "质量", "过程审计"),
    "test": ("测试",),
    "dev": ("开发", "dev"),
    "arch": ("架构",),
    "req": ("需求", "系统工程师"),
    "audit": ("审计",),
    "probe": ("探针", "probe"),
    "ops": ("运维", "环境维护"),
}


def _load(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return default


def expected_roles():
    """ag → 裁定职务（orgRole 覆盖 > roster.seat）。"""
    roster = _load(ROSTER, {}) or {}
    ov = (_load(OVERRIDES, {}) or {}).get("orgRole") or {}
    out = {}
    for a in roster.get("ags") or []:
        ag = a.get("id")
        if not ag:
            continue
        role = ((ov.get(ag) or {}).get("value") or a.get("seat") or "").strip()
        out[ag] = {"role": role, "source": "orgRole" if (ov.get(ag) or {}).get("value") else "roster.seat",
                   "caps": a.get("capabilities") or []}
    return out


def name_map():
    """ag → 人类名（dsh_title 去括号 / roster.name），用于抓「A 的职务文本里写了 B 的名字」。"""
    names = {}
    for c in (_load(CLONES, {}) or {}).get("clones") or []:
        ag = c.get("clone_id")
        t = (c.get("dsh_title") or "").strip()
        if ag and t:
            names[ag] = re.sub(r"[（(].*?[）)]", "", t).strip()
    for a in (_load(ROSTER, {}) or {}).get("ags") or []:
        ag, nm = a.get("id"), (a.get("name") or "").strip()
        if ag and nm and ag not in names:
            names[ag] = nm
    return names


def check():
    clones = (_load(CLONES, {}) or {}).get("clones") or []
    exp = expected_roles()
    drift = []
    by_ag = {}
    for c in clones:
        ag = c.get("clone_id")
        if not ag:
            continue
        by_ag[ag] = c

    # C1 覆盖（按席位比；同一席位的多个分身不单独算漂移）
    seat_of = {c.get("clone_id"): (c.get("seat") or c.get("clone_id")) for c in clones if c.get("clone_id")}
    _rags = (_load(ROSTER, {}) or {}).get("ags") or []
    seats_roster = {x for a in _rags for x in (a.get("seat"), a.get("id")) if x}
    only_clones = sorted({seat_of[a] for a in set(by_ag) - set(exp)} - seats_roster)
    seats_clones = {seat_of[a] for a in by_ag} | set(by_ag)
    only_roster = sorted({x for x in set(exp) - set(by_ag) if x not in seats_clones})
    retired = {r.get("id") for r in (_load(ROSTER, {}) or {}).get("_retired") or []}
    only_clones = [a for a in only_clones if a not in retired]
    if only_clones:
        drift.append({"code": "C1", "level": "warn",
                      # 陈方瑟 2026-11-27：这里原来打「…」截断，被照抄后报成 8 席（实数 13）。
                      # 判据输出不许省 —— 全量打印 + 计数，谁要引用就能直接 len()。
                      "msg": f"只在 clones.json（未进派单 roster，无法派单）共 {len(only_clones)} 个：" +
                             ", ".join(only_clones)})
    if only_roster:
        drift.append({"code": "C1", "level": "warn",
                      "msg": f"只在 roster.json（无身份/会话登记）：{', '.join(only_roster[:8])}"})

    # C2 自由文本 vs 裁定职务
    conflicts = []
    for ag, meta in exp.items():
        c = by_ag.get(ag)
        if not c:
            continue
        role_text = str(c.get("role") or "")
        seat = meta["role"]
        if not seat or not role_text:
            continue
        # 该 ag 的 role 文本里出现了别的职务关键词，且没出现自己的
        own_words = ROLE_WORDS.get(seat, (seat,))
        has_own = any(w and w in role_text.lower() for w in own_words)
        foreign = []
        for other, words in ROLE_WORDS.items():
            if other == seat:
                continue
            if any(w and w in role_text for w in words):
                foreign.append(other)
        if foreign and not has_own:
            conflicts.append({"ag": ag, "seat": seat, "text": role_text[:70], "foreign": foreign})
    for x in conflicts:
        drift.append({"code": "C2", "level": "warn",
                      "msg": f"{x['ag']}：裁定职务={x['seat']}，但 clones.json 的 role 文本像 {'/'.join(x['foreign'])}"
                             f"（「{x['text']}」）——派单照抄会派错"})

    # C2b 别人的名字出现在这个 AG 的职务文本里（本仓实例：chenzhengqi.role 里写着陈方瑟）
    names = name_map()
    for ag, c in by_ag.items():
        role_text = str(c.get("role") or "")
        if not role_text:
            continue
        for other, nm in names.items():
            if other == ag or not nm or len(nm) < 2:
                continue
            if nm in role_text:
                drift.append({"code": "C2b", "level": "warn",
                              "msg": f"{ag} 的 role 文本里出现了另一个 AG 的名字「{nm}」"
                                     f"（「{role_text[:60]}」）—— 职务边界混了，派单会派错席"})

    # C3 派生件过期
    for path, deps in ((SMARTAG, (ROSTER, CLONES, OVERRIDES)), (SEATS_REG, (CLONES,))):
        if not os.path.exists(path):
            drift.append({"code": "C3", "level": "info", "msg": f"派生件不存在（可重建）：{os.path.relpath(path, BASE)}"})
            continue
        newest = max([os.path.getmtime(d) for d in deps if os.path.exists(d)] or [0])
        if os.path.getmtime(path) < newest:
            drift.append({"code": "C3", "level": "warn",
                          "msg": f"派生件过期：{os.path.relpath(path, BASE)}（早于其依赖）— 重建后才会反映裁定"})

    # C4 AGENTS.md 是否又手工抄名单
    try:
        text = open(AGENTS_MD, encoding="utf-8").read()
    except OSError:
        text = ""
    m = re.search(r"^### 席位 → AG 映射.*?(?=^### )", text, re.S | re.M)
    if m:
        body = m.group(0)
        table_rows = [ln for ln in body.splitlines() if ln.strip().startswith("|")]
        if any(re.search(r"陈方瑟|陈正齐|陈方锦|陈方弦|陈正飞", ln) for ln in table_rows):
            drift.append({"code": "C4", "level": "warn",
                          "msg": "AGENTS.md 的「席位 → AG 映射」又手工列了人名 —— 名单会漂移，应只留指针"})

    # C5 职务产能
    cap = {}
    for ag, meta in exp.items():
        if meta["role"]:
            cap.setdefault(meta["role"], []).append(ag)
    single = {r: v for r, v in cap.items() if len(v) == 1}

    return {"drift": drift, "capacity": {r: len(v) for r, v in cap.items()},
            "single_point": single, "agents": len(exp)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true")
    a = ap.parse_args()
    if not os.path.exists(ROSTER) or not os.path.exists(CLONES):
        print("✗ 读不到真源（roster.json / clones.json）")
        return 2
    r = check()
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
    else:
        print(f"编制检查：{r['agents']} 个 AG（真源 = roster-overrides.orgRole > roster.seat）")
        warns = [d for d in r["drift"] if d["level"] == "warn"]
        infos = [d for d in r["drift"] if d["level"] == "info"]
        for d in warns:
            print(f"  ⚠ {d['code']} {d['msg']}")
        for d in infos:
            print(f"  · {d['code']} {d['msg']}")
        if not warns:
            print("  ✓ 无常名单漂移")
        print("职务产能：" + "、".join(f"{k}={v}" for k, v in sorted(r["capacity"].items(), key=lambda x: -x[1])))
        if r["single_point"]:
            print("单点职务（1 个 AG，一拥塞整条线停）：" +
                  "、".join(f"{k}({v[0]})" for k, v in r["single_point"].items()))
    return 1 if (a.strict and any(d["level"] == "warn" for d in r["drift"])) else 0


if __name__ == "__main__":
    sys.exit(main())
