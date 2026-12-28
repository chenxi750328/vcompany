#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""flow-template.py — WORKFLOW 模版注册（唯一的模版写入口）

为什么必须有这一件（块 B）：
  `flow-instance.py create --template X` 只**读**模版集；没有任何件能**登记**模版，
  于是"用模版创建实例"这一步在验证环境里只能靠手改 json（rc=20 E_TEMPLATE_NOT_DOCUMENTED）。
  本件补上写入口，并把"改已有模版"变成必须显式 `--gov-change` 的动作（机制变更要留证）。

真源与环境：
  TEMPLATES_JSON   模版集（默认 config/flow/templates.json）
  TEMPLATE_CHANGES 留痕（默认 data/flow/template-changes.jsonl，append-only）

用法：
  flow-template.py list
  flow-template.py show   --id BASE
  flow-template.py create --id NEW --name 名称 --stages "S1:需求,S2:开发" [--based-on WO-FIX]
  flow-template.py create --id BASE --name 改名 --stages "S1:登记" --update --gov-change "TSK-DEC-xxxx"
  flow-template.py validate

rc：0 成功 ｜ 2 参数/结构非法（空阶段链、阶段 id 重复）｜ 3 已存在（未加 --update）
     ｜ 4 改已有模版但没走 --gov-change ｜ 5 模版集读写失败
"""
import argparse
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TPL = os.environ.get("TEMPLATES_JSON") or os.path.join(ROOT, "config/flow/templates.json")
CHANGES = os.environ.get("TEMPLATE_CHANGES") or os.path.join(ROOT, "data/flow/template-changes.jsonl")


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%S+08:00", time.localtime())


def load():
    try:
        with open(TPL, encoding="utf-8") as f:
            d = json.load(f)
    except FileNotFoundError:
        d = {"meta": {"note": "由 flow-template.py 创建"}, "templates": {}}
    d.setdefault("templates", {})
    return d


def save(d):
    os.makedirs(os.path.dirname(TPL), exist_ok=True)
    tmp = TPL + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, TPL)


def log_change(rec):
    os.makedirs(os.path.dirname(CHANGES), exist_ok=True)
    with open(CHANGES, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def parse_stages(spec):
    """'S1:需求,S2:开发' → [{id,name}]；空/重复 id → (None, 原因)"""
    stages = []
    for chunk in str(spec or "").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if ":" in chunk:
            sid, name = chunk.split(":", 1)
        else:
            sid, name = chunk, chunk
        stages.append({"id": sid.strip(), "name": name.strip()})
    if not stages:
        return None, "阶段链为空：模版没有阶段就没有流程"
    ids = [s["id"] for s in stages]
    if len(set(ids)) != len(ids):
        return None, "阶段 id 重复：%s" % ids
    return stages, ""


def cmd_list(a):
    d = load()
    print(json.dumps({"ok": True, "path": TPL,
                      "templates": sorted(d["templates"])}, ensure_ascii=False))
    return 0


def cmd_show(a):
    d = load()
    t = d["templates"].get(a.id)
    if not t:
        print(json.dumps({"ok": False, "code": "E_TEMPLATE_NOT_FOUND", "id": a.id},
                         ensure_ascii=False))
        return 3
    print(json.dumps({"ok": True, "template": t}, ensure_ascii=False))
    return 0


def cmd_create(a):
    d = load()
    tpls = d["templates"]
    if a.id in tpls and not a.update:
        print(json.dumps({"ok": False, "code": "E_TEMPLATE_EXISTS",
                          "message": "模版 %s 已存在；改它必须 --update --gov-change" % a.id},
                         ensure_ascii=False))
        return 3
    if a.id in tpls and a.update and not a.gov_change:
        print(json.dumps({"ok": False, "code": "E_GOV_CHANGE_REQUIRED",
                          "message": "改已有模版 %s 属机制变更：必须 --gov-change <单号/裁定号>" % a.id},
                         ensure_ascii=False))
        return 4
    stages, why = parse_stages(a.stages)
    if stages is None:
        print(json.dumps({"ok": False, "code": "E_STAGES_INVALID", "message": why},
                         ensure_ascii=False))
        return 2
    tpl = {"id": a.id, "name": a.name or a.id, "based_on": a.based_on,
           "stages": stages, "stage_ids": [s["id"] for s in stages]}
    old = dict(tpls.get(a.id) or {})
    tpls[a.id] = tpl
    try:
        save(d)
    except OSError as e:
        print(json.dumps({"ok": False, "code": "E_TEMPLATE_WRITE_FAILED", "message": str(e)},
                         ensure_ascii=False))
        return 5
    log_change({"ts": now(), "action": "update" if old else "create", "id": a.id,
                "stages": tpl["stage_ids"], "based_on": a.based_on,
                "gov_change": a.gov_change, "by": a.by, "file": TPL,
                "before_stages": old.get("stage_ids")})
    print(json.dumps({"ok": True, "id": a.id, "stage_ids": tpl["stage_ids"],
                      "action": "update" if old else "create", "changes": CHANGES},
                     ensure_ascii=False))
    return 0


def cmd_validate(a):
    d = load()
    problems = []
    for tid, t in (d.get("templates") or {}).items():
        st = t.get("stages") or []
        if not st:
            problems.append("%s: 无阶段" % tid)
        ids = [s.get("id") for s in st]
        if len(set(ids)) != len(ids):
            problems.append("%s: 阶段 id 重复" % tid)
        if t.get("stage_ids") and t["stage_ids"] != ids:
            problems.append("%s: stage_ids 与 stages 不一致" % tid)
    if problems:
        print(json.dumps({"ok": False, "code": "E_TEMPLATE_INVALID", "problems": problems},
                         ensure_ascii=False))
        return 2
    print(json.dumps({"ok": True, "templates": len(d.get("templates") or {})}, ensure_ascii=False))
    return 0


def main():
    ap = argparse.ArgumentParser(description="WORKFLOW 模版注册（唯一写入口）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").set_defaults(f=cmd_list)
    sp = sub.add_parser("show"); sp.add_argument("--id", required=True); sp.set_defaults(f=cmd_show)
    cp = sub.add_parser("create")
    cp.add_argument("--id", required=True)
    cp.add_argument("--name", default="")
    cp.add_argument("--stages", default="", help='"S1:需求,S2:开发"')
    cp.add_argument("--based-on", default="WO-FIX")
    cp.add_argument("--update", action="store_true")
    cp.add_argument("--gov-change", default="")
    cp.add_argument("--by", default=os.environ.get("FLOW_ACTOR", "chenxiaojiu/DP"))
    cp.set_defaults(f=cmd_create)
    sub.add_parser("validate").set_defaults(f=cmd_validate)
    a = ap.parse_args()
    return a.f(a)


if __name__ == "__main__":
    sys.exit(main())
