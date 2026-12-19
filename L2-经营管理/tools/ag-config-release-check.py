#!/usr/bin/env python3
"""ag-config-release-check.py — Z-B10：AG 配置发布链路机检（V2 §8.2）

判据（机判，全绿 ⇒ rc=0；任一红 ⇒ rc=1；工具用法/环境错误 ⇒ rc=2）：

R1 发布链完整（生产注入内容 == 已批规则渲染产物）：
   用 tools/rules-render.py 的 render_inject_block() 从 rules/registry.json 的
   approved/effective 规则**重算**期望注入段，与 config/rules/ag-rules.md 里
   REGISTRY-AUTO:BEGIN/END 之间的实际内容做 sha256 比对。
   ⇒ 一致 = 生产注入内容只能由「批准 → 渲染」这条链产生（开发区改规则文件
     不会改生产注入 hash）；不一致 = 有人手改注入件或批准后没渲染 ⇒ 判红。

R2 开发区绕过检测（未批规则不得进生产注入）：
   registry 里 status ∉ {approved, effective} 的规则 id 若出现在注入段
   （"- <id>〔" 形态）⇒ 开发区改动绕过 GOV-CHANGE 直接进了生产 ⇒ 判红。
   （派单负控的机器化：开发区改规则直接改变生产注入 hash = 绕过还在。）

fail-closed：注入件缺失/标记缺失 ⇒ 判红（不是「没有」而是「不可核验」）。
registry 缺失/不可解析 ⇒ rc=2（工具无法执行，与「判红」区分）。

用法：
  python3 tools/ag-config-release-check.py [--registry PATH] [--ag-md PATH]
      [--rules-render PATH] [--json]

只读：不写任何文件、不改 registry、不跑渲染。
"""

import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys

BEGIN = "<!-- REGISTRY-AUTO:BEGIN -->"
END = "<!-- REGISTRY-AUTO:END -->"
APPROVED_STATUSES = ("approved", "effective")


def repo_root():
    return os.environ.get("AG_ROOT") or os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))


def sha(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def load_render(rules_render_path):
    spec = importlib.util.spec_from_file_location("rules_render", rules_render_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def extract_block(ag_md_text):
    """取 REGISTRY-AUTO 区块（含标记）；标记缺失/不成对 ⇒ None。"""
    i = ag_md_text.find(BEGIN)
    j = ag_md_text.find(END)
    if i < 0 or j < 0 or j < i:
        return None
    return ag_md_text[i:j + len(END)]


def check(registry_path, ag_md_path, rules_render_path):
    """返回 (rc, doc)。rc: 0 绿 / 1 红 / 2 工具错误。"""
    checks = []

    # ---- 读 registry（工具错误 ⇒ rc=2）----
    if not os.path.exists(registry_path):
        return 2, {"rc": 2, "error": f"registry 不存在: {registry_path}（无法核验，非判红）"}
    try:
        with open(registry_path, encoding="utf-8") as f:
            reg = json.load(f)
        rules = reg.get("rules") or []
    except (json.JSONDecodeError, OSError) as e:
        return 2, {"rc": 2, "error": f"registry 不可解析: {e}"}

    try:
        rr = load_render(rules_render_path)
    except Exception as e:
        return 2, {"rc": 2, "error": f"rules-render.py 加载失败: {e}"}
    try:
        expected_block, picked_ids = rr.render_inject_block(rules)
    except Exception as e:
        return 2, {"rc": 2, "error": f"渲染期望注入段失败: {e}"}

    # ---- 读注入件（缺失/标记缺失 ⇒ 判红 fail-closed）----
    if not os.path.exists(ag_md_path):
        checks.append({"name": "R1-发布链完整", "green": False,
                       "reason": f"注入件不存在: {ag_md_path}（不可核验，fail-closed 判红）"})
        checks.append({"name": "R2-开发区绕过", "green": False,
                       "reason": "注入件缺失，无法核验未批规则是否泄漏（fail-closed 判红）"})
        red = sum(1 for c in checks if not c["green"])
        return 1, {"rc": 1, "checks": checks, "summary": f"红 {red} 项 ⇒ FAIL（rc=1）"}
    with open(ag_md_path, encoding="utf-8") as f:
        ag_text = f.read()
    actual_block = extract_block(ag_text)
    if actual_block is None:
        checks.append({"name": "R1-发布链完整", "green": False,
                       "reason": f"注入件缺 REGISTRY-AUTO 标记（{ag_md_path}），不可核验（fail-closed 判红）"})
        checks.append({"name": "R2-开发区绕过", "green": False,
                       "reason": "标记缺失，无法核验（fail-closed 判红）"})
        return 1, {"rc": 1, "checks": checks, "summary": f"红 2 项 ⇒ FAIL（rc=1）"}

    # ---- R1：hash 比对 ----
    h_exp, h_act = sha(expected_block), sha(actual_block)
    if h_exp == h_act:
        checks.append({"name": "R1-发布链完整", "green": True,
                       "reason": f"注入段 sha256 与已批规则渲染产物一致（{h_exp[:16]}…，{len(picked_ids)} 条已批规则）"})
    else:
        checks.append({"name": "R1-发布链完整", "green": False,
                       "reason": f"注入段 sha256 与已批规则渲染产物不一致（实际 {h_act[:16]}… ≠ 期望 {h_exp[:16]}…"
                                 f"）——生产注入内容不是「批准→渲染」链的产物（手改注入件或批准后未渲染）"})

    # ---- R2：未批规则泄漏检测 ----
    unapproved = [r for r in rules if r.get("status") not in APPROVED_STATUSES]
    leaked = [r.get("id") for r in unapproved
              if r.get("id") and f"- {r.get('id')}〔" in actual_block]
    if leaked:
        checks.append({"name": "R2-开发区绕过", "green": False,
                       "reason": f"未批规则进入生产注入段（绕过 GOV-CHANGE）：{', '.join(leaked[:8])}"
                                 f"{'…' if len(leaked) > 8 else ''}"})
    else:
        checks.append({"name": "R2-开发区绕过", "green": True,
                       "reason": f"未批规则 {len(unapproved)} 条均未进注入段（开发区改动不改变生产注入）"})

    red = sum(1 for c in checks if not c["green"])
    rc = 1 if red else 0
    doc = {"rc": rc,
           "registry": registry_path,
           "ag_md": ag_md_path,
           "registry_sha256": sha(json.dumps(reg, ensure_ascii=False, sort_keys=True)),
           "expected_block_sha256": h_exp,
           "actual_block_sha256": h_act,
           "approved_rule_count": len(picked_ids),
           "unapproved_rule_count": len(unapproved),
           "checks": checks,
           "summary": f"红 {red} 项 ⇒ {'FAIL（rc=1）' if red else 'PASS（rc=0）'}"}
    return rc, doc


def main():
    ap = argparse.ArgumentParser(description="AG 配置发布链路机检（Z-B10）")
    root = repo_root()
    ap.add_argument("--registry", default=os.path.join(root, "rules", "registry.json"))
    ap.add_argument("--ag-md", default=os.path.join(root, "config", "rules", "ag-rules.md"))
    ap.add_argument("--rules-render", default=os.path.join(root, "tools", "rules-render.py"))
    ap.add_argument("--json", action="store_true", help="机器可读输出")
    args = ap.parse_args()

    rc, doc = check(args.registry, args.ag_md, args.rules_render)
    if args.json:
        print(json.dumps(doc, ensure_ascii=False, indent=2))
    else:
        if doc.get("error"):
            print(f"[ERR] {doc['error']}")
        for c in doc.get("checks", []):
            print(f"[{'GREEN' if c['green'] else 'RED  '}] {c['name']}：{c['reason']}")
        if doc.get("summary"):
            print(doc["summary"])
    return rc


if __name__ == "__main__":
    sys.exit(main())