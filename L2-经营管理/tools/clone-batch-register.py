#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""clone-batch-register.py —— 按编制表批量登记席位分身（TSK-DEC-0330=A 落地）

背景：
  `config/agnet/clones.json` 长期只有 7 条（main/QWFN/DP/QWFN2 + 3 席），
  而 `reports/smartag-roster.json` 有 29 席 —— 其余席位接派单到「写记录/改台账」
  就卡在身份闸门（tools/identity-gate.py rc=1「会话未登记」）。
  总裁 2026-11-18 TSK-DEC-0330=A 裁：「新增合法注册类 —— 按编制表批次登记其余席位」。

做法：
  1. 读 `reports/smartag-roster.json`（席位/会话真源）+ `config/agnet/clones.json`；
  2. 对每个「roster 有的 ag」且「clones 里没有」的席位，生成一条 clone 条目：
       clone_id = ag / seat = ag / instance_of = ag / sid_current = roster.session
       session_state = live / type = persistent / can_self_verdict = false
       role / roles_allowed / session_roles 取自编制角色（orgRole，缺则 rosterSeat）
       backend_policy / context_budget / cost_budget / memory_injection_policy / scope
       / ledger_actor / l4_tasks 沿用既有条目模板
  3. 跳过三类（不算失败，只报告）：
       - 已登记（clone_id 已在 clones.json）→ 不动既有条目
       - 无会话（roster.session 为空）→ 没有 sid 可绑
       - sid 已被别的 clone 占用 → 防一条会话绑两个分身
  4. `--apply` 时先备份到 `reports/gov-changes/backup-0330-<ts>/`（含 md5），再写回。

用法：
  python3 tools/clone-batch-register.py --dry-run     # 只看计划（默认）
  python3 tools/clone-batch-register.py --apply       # 备份后写入
  python3 tools/clone-batch-register.py --apply --json

红线：
  - 不改已登记条目（只追加新条目；_comment/_naming_ruling 只追加说明）。
  - 注册信息变更依据 = 总裁裁 TSK-DEC-0330=A，写进 _comment。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
from datetime import datetime, timezone, timedelta

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = os.environ.get("DPT_ROOT") or "/home/cx/dptest"
ROSTER = os.path.join(BASE, "reports", "smartag-roster.json")
CLONES = os.path.join(BASE, "config", "agnet", "clones.json")
BACKUP_ROOT = os.path.join(BASE, "reports", "gov-changes")
CST = timezone(timedelta(hours=8))

RULING = "TSK-DEC-0330=A"
RULING_NOTE = ("总裁 2026-11-18 TSK-DEC-0330=A：新增「合法注册类」——按编制表批次登记其余席位；"
               "同时追认 8→6 减册（移出 cog-auditor / CS-CLI / CS-SDK / CS-BRG，新增 chenzhengfei / chenzhengqi）")
# 减册追认（本次一并写进 _naming_ruling / _comment）
RETIRED = ["cog-auditor", "CS-CLI", "CS-SDK", "CS-BRG"]
ADDED = ["chenzhengfei", "chenzhengqi"]

# 编制角色 → 闸门 ROLE_REDLINES 词汇。未列出的原样保留（闸门只会落 DEFAULT_REDLINE，不放大权限）
ROLE_ALIAS = {
    "⚠ ops": "ops", "ops ": "ops",
    "pm_po": "pm_po",
}


def _now():
    return datetime.now(CST).strftime("%Y-%m-%dT%H:%M:%S+08:00")


def _clean_role(agent):
    """编制角色优先；缺则 roster 席位；再缺标 unassigned（不臆造权限）。"""
    for raw in (agent.get("orgRole"), agent.get("rosterSeat")):
        s = str(raw or "").strip()
        if not s:
            continue
        s = ROLE_ALIAS.get(s, s)
        s = s.replace("⚠", "").strip()
        if s and s not in ("—", "-", "无", "（无）"):
            return s
    return "unassigned"


def _template(clones):
    """取既有条目作字段模板（优先 main，其次任一 persistent）。"""
    for c in clones.get("clones", []):
        if c.get("clone_id") == "main":
            return c
    for c in clones.get("clones", []):
        if c.get("type") == "persistent":
            return c
    return clones.get("clones", [{}])[0]


def build_plan():
    roster = json.load(open(ROSTER, encoding="utf-8"))
    clones = json.load(open(CLONES, encoding="utf-8"))
    tpl = _template(clones)

    have = {c.get("clone_id") for c in clones.get("clones", [])}
    used_sid = {}
    for c in clones.get("clones", []):
        sid = c.get("sid_current")
        if sid:
            used_sid[sid] = c.get("clone_id")

    to_add, skipped = [], []
    for a in roster.get("agents", []):
        ag = str(a.get("ag") or "").strip()
        if not ag:
            continue
        sid = str(a.get("session") or "").strip()
        if ag in have:
            skipped.append({"ag": ag, "why": "已登记（不动既有条目）", "clone": ag})
            continue
        if not sid:
            skipped.append({"ag": ag, "why": "roster 无会话（无可绑 sid）", "clone": None})
            continue
        if sid in used_sid:
            skipped.append({"ag": ag, "why": "sid 已被 %s 占用（防一会话绑两分身）" % used_sid[sid],
                            "clone": used_sid[sid]})
            continue

        role = _clean_role(a)
        entry = {
            "clone_id": ag,
            "role": role,
            "roles_allowed": [role],
            "session_roles": [role],
            "backend_policy": tpl.get("backend_policy", ""),
            "scope": list(a.get("projects") or []) or list(tpl.get("scope") or []),
            "context_budget": dict(tpl.get("context_budget") or {}),
            "ledger_actor": ag,
            "can_self_verdict": False,
            "l4_tasks": [{
                "id": "L4-%s-1" % ag.split("-")[0].upper(),
                "trigger": "总裁/VP 派单（已建单必带 task_id）",
                "tool": "本会话 + 派单指定工具",
                "acceptance": "每条指令有闭环 + 可复算证据 + 回执落 data/%s/outbox/" % ag,
            }],
            "sid_current": sid,
            "sid_history": [{"sid": sid, "since": _now(),
                             "note": "TSK-DEC-0330=A 按编制表批次登记（首次绑定）"}],
            "memory_injection_policy": dict(tpl.get("memory_injection_policy") or {}),
            "type": "persistent",
            "cost_budget": dict(tpl.get("cost_budget") or {}),
            "seat": ag,
            "instance_of": ag,
            "status": "registered",
            "session_state": "live",
            "dsh_title": str(a.get("display") or ag),
            "backend_endpoint": str(a.get("backend") or ""),
            "note": "登记依据 %s；编制角色=%s；roster 席位=%s；preset=%s" % (
                RULING, role, a.get("rosterSeat") or "—", a.get("preset") or "—"),
        }
        to_add.append(entry)
        used_sid[sid] = ag

    return clones, to_add, skipped


def apply_plan(clones, to_add):
    ts = datetime.now(CST).strftime("%Y%m%dT%H%M%S")
    bk = os.path.join(BACKUP_ROOT, "backup-0330-%s" % ts)
    os.makedirs(bk, exist_ok=True)
    dst = os.path.join(bk, "clones.json")
    shutil.copy2(CLONES, dst)
    md5 = hashlib.md5(open(dst, "rb").read()).hexdigest()
    with open(os.path.join(bk, "MD5SUMS"), "w", encoding="utf-8") as f:
        f.write("%s  clones.json\n" % md5)

    out = json.loads(json.dumps(clones))  # 深拷贝
    out.setdefault("clones", []).extend(to_add)
    out["updated_at"] = _now()
    prev_comment = str(out.get("_comment") or "")
    out["_comment"] = (prev_comment + "；2026-11-18 %s：按编制表批次登记 %d 席（合法注册类）；"
                       "追认 8→6 减册（移出 %s；新增 %s）"
                       % (RULING, len(to_add), "/".join(RETIRED), "/".join(ADDED))).strip("；")
    prev_naming = str(out.get("_naming_ruling") or "")
    out["_naming_ruling"] = (prev_naming + "｜2026-11-18 %s 追认 8→6 减册：移出 %s，新增 %s"
                             % (RULING, "/".join(RETIRED), "/".join(ADDED))).strip("｜")
    out["_registration_ruling"] = RULING_NOTE

    tmp = CLONES + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
        f.write("\n")
    # JSON 自校验后再落盘
    json.load(open(tmp, encoding="utf-8"))
    os.replace(tmp, CLONES)
    return bk, md5


def main():
    ap = _UP(description="按编制表批量登记席位分身（TSK-DEC-0330=A）")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--dry-run", action="store_true", help="只看计划（默认）")
    g.add_argument("--apply", action="store_true", help="备份后写入 clones.json")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    clones, to_add, skipped = build_plan()
    if a.json:
        print(json.dumps({"to_add": to_add, "skipped": skipped,
                          "applied": False}, ensure_ascii=False, indent=1))
    else:
        print("计划新增 %d 条 ｜ 跳过 %d 条" % (len(to_add), len(skipped)))
        for e in to_add:
            print("  + %-22s role=%-10s sid=%s" % (e["clone_id"], e["role"], e["sid_current"][:26]))
        for s in skipped:
            print("  · 跳过 %-22s %s" % (s["ag"], s["why"]))

    if not a.apply:
        return 0
    bk, md5 = apply_plan(clones, to_add)
    print("已写入 %s（+%d 条）｜备份 %s（md5=%s）" % (CLONES, len(to_add), bk, md5))
    return 0


if __name__ == "__main__":
    sys.exit(main())
