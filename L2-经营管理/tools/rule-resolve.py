#!/usr/bin/env python3
"""规则 id 解析统一入口（0436 ②）：
- context=current：现网规则（current_to_final）
- context=parent：历史 parent 内容（parent_to_final，内容 alias 优先）
- 无 context 且裸号二义：不猜，resolved=null + candidates，退出码 2
"""
import argparse
import json
import os
import sys

BASE = "/home/cx/dptest"
MAP = f"{BASE}/reports/rules-restore-20261123.json"
REGISTRY = f"{BASE}/rules/registry.json"


def _from_registry(rid):
    """2026-11-25 DP：resolver 原来只读 11-23 的快照 ⇒ 之后新批的规则一律 UNKNOWN，
    而注入件的索引行恰恰告诉 AG「全文去查 rule-resolve」。改成 registry 优先（当前批准状态的唯一真源）。"""
    try:
        d = json.load(open(REGISTRY, encoding="utf-8"))
    except Exception:
        return None
    for r in (d.get("rules") or d.get("items") or []):
        if isinstance(r, dict) and str(r.get("id")) == rid:
            return {"text": r.get("text"), "kind": r.get("kind"),
                    "scope": r.get("scope"), "status": r.get("status"),
                    "approved_at": r.get("approved_at") or r.get("rejected_at"),
                    "evidence": r.get("evidence"), "source": "registry"}
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", required=False)
    ap.add_argument("--context", choices=("current", "parent"))
    ap.add_argument("--format", choices=("json", "text"), default="text")
    ap.add_argument("--map", default=MAP)
    ap.add_argument("--check-all", action="store_true",
                    help="判据：registry 里每条 approved 规则都必须能被本解析器取到全文；任一 UNKNOWN ⇒ rc=1")
    a = ap.parse_args()
    if not a.id and not a.check_all:
        ap.error("需要 --id 或 --check-all")
    if a.check_all:
        d = json.load(open(REGISTRY, encoding="utf-8"))
        ids = [str(r.get("id")) for r in (d.get("rules") or d.get("items") or [])
               if isinstance(r, dict) and str(r.get("status")) == "approved"]
        miss = [i for i in ids if not _from_registry(i)]
        print("  已批规则 %d 条；取不到全文 %d 条%s" % (len(ids), len(miss), ("：" + ",".join(miss[:5])) if miss else ""))
        return 0 if not miss else 1

    m = json.load(open(a.map, encoding="utf-8"))
    cur = m.get("current_to_final", {})
    par = m.get("parent_to_final", {})
    amb = m.get("ambiguous_ids", {})
    rid = a.id

    # registry 的 id 是唯一真源，先查它（R-003 这类历史裸号在 registry 里就是唯一一条，不该再报二义）
    if rid and (a.context or "current") == "current":
        _hit0 = _from_registry(rid)
        if _hit0:
            print(json.dumps({"id": rid, "context": "current", "resolved": _hit0,
                              "ambiguous": False, "candidates": []}, ensure_ascii=False, indent=1)
                  if a.format == "json"
                  else "%s  [%s] %s" % (rid, _hit0.get("kind"), _hit0.get("text")))
            return 0

    candidates = []
    if rid in amb:
        candidates = sorted({amb[rid]["current"], amb[rid]["parent"]})
    ambiguous = bool(candidates)

    if a.context is None and ambiguous:
        out = {"id": rid, "context": None, "resolved": None, "ambiguous": True,
               "candidates": candidates,
               "error": "ambiguous_bare_id", "message": "裸号二义，必须指定 --context current|parent"}
        if a.format == "json":
            print(json.dumps(out, ensure_ascii=False))
        else:
            print(f"AMBIGUOUS {rid}: candidates={candidates}；请加 --context current|parent")
        return 2

    ctx = a.context or "current"
    if ctx == "current":
        _hit = _from_registry(rid)
        if _hit:
            out = {"id": rid, "context": ctx, "resolved": _hit, "ambiguous": ambiguous,
                   "candidates": candidates}
            print(json.dumps(out, ensure_ascii=False, indent=1) if a.format == "json"
                  else "%s  [%s] %s" % (rid, _hit.get("kind"), _hit.get("text")))
            return 0
    table = cur if ctx == "current" else par
    if rid not in table:
        out = {"id": rid, "context": ctx, "resolved": None, "ambiguous": ambiguous,
               "candidates": candidates, "error": "unknown_id"}
        if a.format == "json":
            print(json.dumps(out, ensure_ascii=False))
        else:
            print(f"UNKNOWN {rid} in context={ctx}")
        return 1

    out = {"id": rid, "context": ctx, "resolved": table[rid], "ambiguous": ambiguous,
           "candidates": candidates}
    if a.format == "json":
        print(json.dumps(out, ensure_ascii=False))
    else:
        print(out["resolved"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
