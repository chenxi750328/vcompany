#!/usr/bin/env python3
"""tools/gen-smartag-roster.py — 生成 SmartAG 编制表（真源）

总裁 2026-11-01 令：「从当前的 preset 和 VC 项目的席位表里恢复出来，然后以后都用这个当做真源。」

输入（全部只读）：
  /home/cx/dsh-bundles/vcompany-*/cordis.patch.yml   preset 的 persona 身份行（AG ID + 显示名）
  /home/cx/vcompany/data/ag-identity-registry.json    VC 身份注册表（orgRole / identityFile / channel）
  config/dispatch/roster.json                         派单视图（席位 / 会话 / 后端 / 状态）

输出：
  docs/02-org/smartag编制表_V1.md        人读
  reports/smartag-roster.json            机读（后续校验一律读这份）

字段口径（冲突时的取值规则，显式写进表里，不静默选边）：
  orgRole     优先 VC 注册表；缺失则用 roster.seat；两者不一致 → 标 ⚠ 并同时列出
  display     优先 preset persona；缺失则 VC displayName / roster.name
  l1/chan     VC 注册表
  preset      ~/dsh-bundles 下实际存在的包
  session      roster.session_id（DSH 会话）
  backend      roster.actual_backend || backend

用法：
  python3 tools/gen-smartag-roster.py            # 生成并覆盖两份输出
  python3 tools/gen-smartag-roster.py --check    # 只比对，不写（CI 用）
"""
import argparse
import datetime
import glob
import json
import os
import re
import sys

BASE = "/home/cx/dptest"
BUNDLES = "/home/cx/dsh-bundles"
VC_REG = "/home/cx/vcompany/data/ag-identity-registry.json"
ROSTER = os.path.join(BASE, "config/dispatch/roster.json")
OVERRIDES = os.path.join(BASE, "config/dispatch/roster-overrides.json")
OUT_MD = os.path.join(BASE, "docs/02-org/smartag编制表_V1.md")
OUT_JSON = os.path.join(BASE, "reports/smartag-roster.json")


def load_presets():
    out = {}
    for d in glob.glob(os.path.join(BUNDLES, "vcompany-*")):
        f = os.path.join(d, "cordis.patch.yml")
        if not os.path.exists(f):
            continue
        text = open(f, encoding="utf-8", errors="replace").read()
        m = re.search(r"你是 vcompany 的 AG「([^」]+)」（AG ID: ([\w-]+)）", text)
        if not m:
            continue
        out[m.group(2)] = {"display": m.group(1), "preset": os.path.basename(d)}
    return out


def load_vc():
    data = json.load(open(VC_REG, encoding="utf-8"))
    out = {}
    overrides = load_overrides()
    remap = overrides.get("vcIdRemap", {})
    for a in data.get("agents", []):
        mid = a.get("memberId", "")
        ag = mid[3:] if mid.startswith("ag-") else mid
        rule = remap.get(ag)
        if rule and rule.get("onlyDisplayName") in (None, a.get("displayName")):
            a = dict(a, _originalId=ag)
            ag = rule["to"]
        out[ag] = a
    return out, data.get("updatedAt", "")


def load_overrides():
    try:
        return json.load(open(OVERRIDES, encoding="utf-8"))
    except Exception:
        return {}


def load_roster():
    data = json.load(open(ROSTER, encoding="utf-8"))
    return {a["id"]: a for a in data.get("ags", [])}


def build():
    presets = load_presets()
    vc, vc_updated = load_vc()
    roster = load_roster()
    overrides = load_overrides()
    role_override = overrides.get("orgRole", {})
    aliases = overrides.get("aliases", {})
    alias_rev = {}
    for old, new in aliases.items():
        alias_rev.setdefault(new, []).append(old)
    sess_map = {}
    try:
        sess_map = json.load(open("/home/cx/dptest/config/dispatch/sessions.json", encoding="utf-8")).get("sessions", {})
    except Exception:
        sess_map = {}
    try:
        proj_cfg = json.load(open("/home/cx/dptest/config/dispatch/projects.json", encoding="utf-8"))
    except Exception:
        proj_cfg = {}
    proj_default = proj_cfg.get("default", ["smartag"])
    proj_seats = proj_cfg.get("seats", {})
    rows = []
    alias_keys = set(aliases)
    canon = {aliases.get(x, x) for x in set(presets) | set(vc) | set(roster)}
    for ag in sorted(canon):
        # 主 ID 缺失时回落到别名
        olds = [o for o, n in aliases.items() if n == ag]
        p = presets.get(ag) or next((presets[o] for o in olds if o in presets), {})
        v = vc.get(ag) or next((vc[o] for o in olds if o in vc), {})
        r = roster.get(ag) or next((roster[o] for o in olds if o in roster), {})
        vc_role = v.get("orgRole", "")
        if ag in role_override:
            vc_role = role_override[ag]["value"]
        r_seat = r.get("seat", "")
        conflict = bool(vc_role and r_seat and vc_role != r_seat)
        rows.append(
            {
                "ag": ag,
                "display": p.get("display") or v.get("displayName") or r.get("name", ""),
                "orgRole": vc_role,
                "rosterSeat": r_seat,
                "conflict": conflict,
                "l1": (("vcompany:" if v else "") + (v.get("identityFile") or "")),
                "legacyChannel": v.get("channel", ""),
                "oldIds": alias_rev.get(ag, []),
                "roleNote": role_override.get(ag, {}).get("note", ""),
                "l1Status": v.get("l1Status", ""),
                "preset": p.get("preset", ""),
                "session": sess_map.get(ag) or r.get("session_id", ""),
                "backend": r.get("actual_backend") or r.get("backend", ""),
                "status": r.get("status", ""),
                "projects": proj_seats.get(ag, proj_default),
            }
        )
    return {
        "schemaVersion": "smartag-roster-v1",
        "generatedAt": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "sources": {
            "presets": os.path.join(BUNDLES, "vcompany-*/cordis.patch.yml"),
            "vcIdentityRegistry": VC_REG,
            "vcUpdatedAt": vc_updated,
            "roster": ROSTER,
        },
        "counts": {
            "total": len(rows),
            "withPreset": sum(1 for x in rows if x["preset"]),
            "withVcRole": sum(1 for x in rows if x["orgRole"]),
            "withSession": sum(1 for x in rows if x["session"]),
            "conflicts": sum(1 for x in rows if x["conflict"]),
        },
        "agents": rows,
    }


def render_md(doc):
    c = doc["counts"]
    lines = [
        "# SmartAG 编制表 · V1（真源）",
        "",
        f"> 生成：`python3 tools/gen-smartag-roster.py` · {doc['generatedAt']}",
        "> 真源输入：preset persona + VC `ag-identity-registry.json` + `config/dispatch/roster.json`",
        "> 机读版：`reports/smartag-roster.json`（后续校验一律读这份，不再各自解析 preset）",
        "",
        f"**统计**：共 {c['total']} 席 ｜ 有 preset {c['withPreset']} ｜ 有 VC orgRole {c['withVcRole']} ｜ 有会话 {c['withSession']} ｜ ⚠ 角色冲突 {c['conflicts']}",
        "",
        "## 席位总表",
        "",
        "| AG ID | 显示名 | 编制角色 | 参与项目 | roster 席位 | 旧ID/别名 | L1 文件 | preset | DSH 会话 | 后端 | 状态 |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for x in doc["agents"]:
        role = x["orgRole"] or "（无）"
        seat = x["rosterSeat"] or "—"
        if x["conflict"]:
            role = f"⚠ {role}"
            seat = f"⚠ {seat}"
        sess = (x["session"] or "—")
        sess = sess.replace("session-", "")[:8] if sess != "—" else sess
        lines.append(
            "| `{ag}` | {display} | {role} | {projects} | {seat} | {oldids} | {l1} | {preset} | {sess} | {backend} | {status} |".format(
                ag=x["ag"],
                display=x["display"] or "—",
                role=role,
                seat=seat,
                l1=(x["l1"] or "—"),
                oldids=(", ".join(x["oldIds"]) or "—"),
                projects=("、".join(x.get("projects") or []) or "—"),
                preset=(x["preset"] or "—"),
                sess=sess,
                backend=(x["backend"] or "—"),
                status=(x["status"] or "—"),
            )
        )
    conflicts = [x for x in doc["agents"] if x["conflict"]]
    lines += ["", "## ⚠ 角色冲突（需总裁裁定）", ""]
    if conflicts:
        lines += ["| AG ID | 显示名 | 岗位 | 参与项目 | roster seat | 裁定/处置 |", "|---|---|---|---|---|---|"]
        for x in conflicts:
            note = x.get("roleNote") or {
                "chenfangjin": "待总裁裁定",
                "chenxiaoqi": "命名差异（ccb_chair ≡ ccb），无需裁定",
            }.get(x["ag"], "待总裁裁定")
            lines.append(
                f"| `{x['ag']}` | {x['display']} | {x['orgRole']} | "
                f"{'、'.join(x.get('projects') or [])} | {x['rosterSeat']} | {note} |"
            )
    else:
        lines.append("（无）")
    missing_vc = [x["ag"] for x in doc["agents"] if not x["orgRole"]]
    missing_preset = [x["ag"] for x in doc["agents"] if not x["preset"]]
    lines += ["", "## 缺口", ""]
    lines.append("- **VC 注册表无记录**（编制角色未知）：" + (", ".join(f"`{a}`" for a in missing_vc) or "（无）"))
    lines.append("- **无 preset**（无 DSH 入口）：" + (", ".join(f"`{a}`" for a in missing_preset) or "（无）"))
    lines += ["", "## 口径说明", "",
              "- `编制角色` 取 VC `ag-identity-registry.json` 的 `orgRole`（平台无关）；缺失时留空，不用路由表的 capability 顶替。",
              "- `roster 席位` 取 `config/dispatch/roster.json` 的 `seat`（派单视图）。",
              "- 两者不一致 → 标 ⚠ 并同时列出，**不静默选边**。",
              "- VC 的 `channel` 字段（openclaw/cursor/gemini…）是 2026-06 记录的历史通道，**仅存档**在 JSON 的 `legacyChannel`，不进表、不代表现状。",
              "- 路由（模型/后端档位）不在本表：见 smartag `data/ag-capability-registry.json`，它只作路由，不作身份。",
              ""]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="只比对不写")
    args = ap.parse_args()
    doc = build()
    md = render_md(doc)
    if args.check:
        old = json.load(open(OUT_JSON, encoding="utf-8")) if os.path.exists(OUT_JSON) else None
        if not old or old.get("agents") != doc["agents"]:
            print("DIFF: 编制表与真源输入不一致，请运行 python3 tools/gen-smartag-roster.py")
            return 1
        print("OK: 编制表与真源输入一致")
        return 0
    os.makedirs(os.path.dirname(OUT_MD), exist_ok=True)
    open(OUT_MD, "w", encoding="utf-8").write(md)
    json.dump(doc, open(OUT_JSON, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("已生成：")
    print("  ", OUT_MD)
    print("  ", OUT_JSON)
    print("   统计:", doc["counts"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
