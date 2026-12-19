#!/usr/bin/env python3
"""按 id 取守则全文（注入件里那句「需要全文时读 … 或 python3 tools/rules-get.py --id <R-id>」的落地）。

2026-11-25 DP：注入段（config/rules/ag-rules.md 末尾）写着可以用本命令取全文，
但 tools/rules-get.py **从来不存在** ⇒ 每个 AG 被指向一条跑不通的路，只能看到注入那行截断标题。
本文件补上该入口。

真源：rules/registry.json（rules[] 里每条含 text/kind/scope/status/evidence）。
RULES.md 是渲染产物，仅作兜底（registry 读不到时按 id 就近截取一段）。

用法：
  python3 tools/rules-get.py --id R-20261212
  python3 tools/rules-get.py --id R-20261212 --json     # 机器读
  python3 tools/rules-get.py --list                     # 列全部已批 id + 标题首句
"""
import argparse
import json
import pathlib
import sys

BASE = pathlib.Path(__file__).resolve().parent.parent
REG = BASE / "rules/registry.json"
RULES_MD = BASE / "rules/RULES.md"


def load_rules():
    try:
        d = json.loads(REG.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"E_REGISTRY_UNREADABLE: {REG}（{e}）", file=sys.stderr)
        return None
    rules = d.get("rules") if isinstance(d, dict) else d
    return rules or []


def find(rid):
    for r in load_rules() or []:
        if r.get("id") == rid:
            return r
    return None


def fallback_from_md(rid):
    """registry 里查不到时，从 RULES.md 就近抓一段（只作兜底，不作为真源）。"""
    try:
        lines = RULES_MD.read_text(encoding="utf-8").splitlines()
    except Exception:
        return None
    for i, l in enumerate(lines):
        if rid in l:
            return "\n".join(lines[max(0, i - 1):i + 12]).strip()
    return None


def main():
    ap = argparse.ArgumentParser(description="按 id 取守则全文")
    ap.add_argument("--id", help="守则 id，如 R-20261212")
    ap.add_argument("--json", action="store_true", help="输出 JSON（机器读）")
    ap.add_argument("--list", action="store_true", help="列出全部守则 id 与标题首句")
    a = ap.parse_args()

    if a.list:
        for r in load_rules() or []:
            first = (r.get("text") or "").strip().splitlines()[0][:60] if r.get("text") else ""
            print(f"{r.get('id')}\t{r.get('status')}\t{r.get('kind')}\t{first}")
        return 0

    if not a.id:
        ap.print_help()
        return 2

    r = find(a.id)
    if not r:
        fb = fallback_from_md(a.id)
        if fb:
            print(f"（registry 无此 id，以下取自 RULES.md 兜底）\n{fb}")
            return 0
        print(f"E_RULE_NOT_FOUND: {a.id}（registry 与 RULES.md 均无）", file=sys.stderr)
        return 3

    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0

    print(f"id      : {r.get('id')}")
    print(f"状态    : {r.get('status')}    类型: {r.get('kind')}    scope: {r.get('scope')}")
    if r.get("approved_at"):
        print(f"批准    : {r.get('approved_at')}")
    if r.get("evidence"):
        print(f"依据    : {str(r.get('evidence'))[:200]}")
    print("正文    :")
    for line in (r.get("text") or "（空）").splitlines():
        print("  " + line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
