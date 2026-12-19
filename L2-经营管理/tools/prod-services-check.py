#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生产服务清单机检（TSK-DEL-0969 · §8.1 Z-G2 声明阶段）。

判据（V2 §5 / §8.1 Z-G2 · PL 裁决 chat-20261216-115148-645e7e 对齐）：
  - 清单格式合法：顶层是 {"services": [...]} 或直接是 [...]。
  - §5 红判据只有两条：
      红1 运行服务不在清单（live 枚举比对职责，属 Z-G2 门禁组合；本工具只读
          清单文件，承担不了，故不在本判据内——如实声明，不假装覆盖）；
      红2 owner 为空（没有归属人 ⇒ 判红；Z-G2 负控：删 owner 必须判红）。
  - 声明阶段无真源的字段判黄不判红：project / version_source / rollback_cmd /
    health_cmd 为空 ⇒ 告警（黄），不影响 rc（rollback_cmd 声明阶段无真源，
    判红会让 M2 永不可达）。unit 缺失 ⇒ 行不可识别、无法对清单 ⇒ 判红。

退出码：0 = 无红；1 = 有红；2 = 工具自身错误（文件不存在 / 坏 JSON / 结构不对）。
黄是合法挂账，不是工具失败；红是合法发现，不是工具失败。

自证：python3 tools/_test-prod-services-check.py（R-20261211 三阶）。
"""
import argparse
import json
import os
import sys

REQUIRED = ["unit", "project", "owner", "version_source", "rollback_cmd", "health_cmd"]
# §5 红判据只有两条（PL 裁决 chat-20261216-115148-645e7e）：owner 空判红；
# 声明阶段无真源字段（project/version_source/rollback_cmd/health_cmd）空判黄。
RED_FIELDS = ["owner"]
WARN_FIELDS = ["project", "version_source", "rollback_cmd", "health_cmd"]


def _empty(svc, field):
    if field not in svc:
        return True
    val = svc.get(field)
    return val is None or (isinstance(val, str) and val.strip() == "")


def repo_root():
    # tools/prod-services-check.py -> 上上级
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def default_services_path():
    return os.path.join(repo_root(), "data", "ops", "prod-services.json")


def load(path):
    """返回 (services_list, err)。err 非空 ⇒ 工具级错误（rc=2）。"""
    if not os.path.isfile(path):
        return None, "清单文件不存在: %s（§5 机读件待建）" % path
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        return None, "清单文件不是合法 JSON: %s" % e
    if isinstance(doc, list):
        return doc, None
    if isinstance(doc, dict):
        svcs = doc.get("services")
        if isinstance(svcs, list):
            return svcs, None
        return None, "清单缺 services 列表（顶层键: %s）" % ",".join(sorted(doc.keys()))
    return None, "清单顶层类型不对（应为 object 或 array，实为 %s）" % type(doc).__name__


def run(path):
    """返回 (ok, rc, results)。results=[{unit, ok, errs}]；rc: 0/1/2。"""
    services, err = load(path)
    if err:
        return False, 2, [{"unit": "*", "ok": False, "errs": [err], "warns": []}]
    if not services:
        return False, 1, [{"unit": "*", "ok": False, "errs": ["services 为空（没有任何生产服务声明）"], "warns": []}]
    results = []
    for i, svc in enumerate(services):
        if not isinstance(svc, dict):
            results.append({"unit": "#%d" % i, "ok": False,
                            "errs": ["第 %d 条不是 object" % i], "warns": []})
            continue
        unit = str(svc.get("unit") or ("#%d" % i))
        errs = []
        warns = []
        if _empty(svc, "unit"):
            errs.append("缺 unit（行不可识别，无法对清单 ⇒ 红）")
        for field in RED_FIELDS:
            if _empty(svc, field):
                errs.append("必填字段 %s 为空（无归属 ⇒ 红，§5 判据二）" % field)
        for field in WARN_FIELDS:
            if _empty(svc, field):
                warns.append("%s 为空（声明阶段黄，§5 红判据仅两条，不影响 rc）" % field)
        results.append({"unit": unit, "ok": not errs, "errs": errs, "warns": warns})
    ok = all(r["ok"] for r in results)
    return ok, (0 if ok else 1), results


def main():
    ap = argparse.ArgumentParser(description="生产服务清单机检（TSK-DEL-0969 Z-G2）")
    ap.add_argument("--services", default=None,
                    help="prod-services.json 路径（默认: 本仓 data/ops/prod-services.json）")
    ap.add_argument("--lint", action="store_true", help="声明阶段判据（Z-G2）：§5 两条红判据（owner 空判红），无真源字段空判黄")
    ap.add_argument("--json", action="store_true", help="机器可读输出")
    a = ap.parse_args()
    path = a.services or default_services_path()
    ok, rc, results = run(path)
    if a.json:
        print(json.dumps({"ok": ok, "rc": rc, "services_path": path,
                          "results": results}, ensure_ascii=False, indent=1))
    else:
        print("=== prod-services-check %s ===" % path)
        for r in results:
            mark = "✅" if r["ok"] else "❌"
            if r["ok"] and r.get("warns"):
                mark = "⚠️"
            print("%s %s" % (mark, r["unit"]))
            for e in r["errs"]:
                print("   红: %s" % e)
            for w in r.get("warns", []):
                print("   黄: %s" % w)
        n_red = sum(1 for r in results if not r["ok"])
        n_warn = sum(1 for r in results if r["ok"] and r.get("warns"))
        print("--- 服务 %d 条，红 %d 条，黄 %d 条 ⇒ %s" % (len(results), n_red, n_warn,
                                                          "PASS" if ok else "FAIL"))
    sys.exit(rc)


if __name__ == "__main__":
    main()