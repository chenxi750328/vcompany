#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CI 门禁登记表机检（TSK-DEL-0969 · §8.1 Z-G3 声明阶段）。

判据（V2 §8.1 Z-G3）：
  - 登记表格式合法：顶层是 {"checks": [...]} 或直接是 [...]。
  - 每条检查必须登记为「阻断」或「告警」之一（class ∈ {阻断, 告警}）。
    class 为空或取值不在集合 ⇒ 判红。
  - 每条检查必须写明归属人（owner 非空）。owner 为空 ⇒ 判红
    （Z-G3 负控：漏登记归属人必须判红）。

退出码：0 = 全过；1 = 有红；2 = 工具自身错误（文件不存在 / 坏 JSON / 结构不对）。
声明阶段允许 class/owner 尚待补，但本判据就是查它们齐不齐；不齐即红，红是合法发现。

自证：python3 tools/_test-ci-gate-registry-check.py（R-20261211 三阶）。
"""
import argparse
import json
import os
import sys

VALID_CLASS = {"阻断", "告警"}


def repo_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def default_registry_path():
    return os.path.join(repo_root(), "data", "ops", "ci-gate-registry.json")


def load(path):
    """返回 (checks_list, err)。err 非空 ⇒ 工具级错误（rc=2）。"""
    if not os.path.isfile(path):
        return None, "登记表文件不存在: %s（§8.1 机读件待建）" % path
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        return None, "登记表文件不是合法 JSON: %s" % e
    if isinstance(doc, list):
        return doc, None
    if isinstance(doc, dict):
        checks = doc.get("checks")
        if isinstance(checks, list):
            return checks, None
        return None, "登记表缺 checks 列表（顶层键: %s）" % ",".join(sorted(doc.keys()))
    return None, "登记表顶层类型不对（应为 object 或 array，实为 %s）" % type(doc).__name__


def run(path):
    """返回 (ok, rc, results)。results=[{name, ok, errs}]；rc: 0/1/2。"""
    checks, err = load(path)
    if err:
        return False, 2, [{"name": "*", "ok": False, "errs": [err]}]
    if not checks:
        return False, 1, [{"name": "*", "ok": False,
                           "errs": ["checks 为空（没有任何 CI 检查登记）"]}]
    results = []
    for i, chk in enumerate(checks):
        if not isinstance(chk, dict):
            results.append({"name": "#%d" % i, "ok": False,
                            "errs": ["第 %d 条不是 object" % i]})
            continue
        name = str(chk.get("name") or ("#%d" % i))
        errs = []
        cls = chk.get("class")
        if "class" not in chk:
            errs.append("缺 class 字段（未登记为阻断/告警）")
        elif cls not in VALID_CLASS:
            errs.append("class 取值非法: %r（应为 阻断/告警 之一）" % cls)
        owner = chk.get("owner")
        if "owner" not in chk:
            errs.append("缺 owner 字段（漏登记归属人）")
        elif owner is None or (isinstance(owner, str) and owner.strip() == ""):
            errs.append("owner 为空（漏登记归属人）")
        results.append({"name": name, "ok": not errs, "errs": errs})
    ok = all(r["ok"] for r in results)
    return ok, (0 if ok else 1), results


def main():
    ap = argparse.ArgumentParser(description="CI 门禁登记表机检（TSK-DEL-0969 Z-G3）")
    ap.add_argument("--registry", default=None,
                    help="ci-gate-registry.json 路径（默认: 本仓 data/ops/ci-gate-registry.json）")
    ap.add_argument("--json", action="store_true", help="机器可读输出")
    a = ap.parse_args()
    path = a.registry or default_registry_path()
    ok, rc, results = run(path)
    if a.json:
        print(json.dumps({"ok": ok, "rc": rc, "registry_path": path,
                          "results": results}, ensure_ascii=False, indent=1))
    else:
        print("=== ci-gate-registry-check %s ===" % path)
        for r in results:
            mark = "✅" if r["ok"] else "❌"
            print("%s %s" % (mark, r["name"]))
            for e in r["errs"]:
                print("   红: %s" % e)
        n_red = sum(1 for r in results if not r["ok"])
        print("--- 检查 %d 条，红 %d 条 ⇒ %s" % (len(results), n_red,
                                              "PASS" if ok else "FAIL"))
    sys.exit(rc)


if __name__ == "__main__":
    main()