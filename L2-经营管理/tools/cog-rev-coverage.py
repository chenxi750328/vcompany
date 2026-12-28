#!/usr/bin/env python3
"""cog-rev-coverage.py —— 评审意见 → WO → 复算草稿 的覆盖对账

复算三件事：
1) 每条未闭环批注是否被某个 WO-REV 覆盖（annotation_seqs）
2) 每个 WO-REV 是否有 draft_path 且文件真实存在
3) 每个草稿是否标注「待总裁闭环」（不代答、不自签的落痕）

rc=0 覆盖完整；rc=1 有缺口。
"""
import json
import pathlib
import sys
import urllib.parse
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from closes_test_flag import is_test_row

ANN = pathlib.Path("/home/cx/dptest/reviews-site/data/annotations.jsonl")
CLOSES = pathlib.Path("/home/cx/dptest/reviews-site/data/closes.jsonl")
WO = pathlib.Path("/home/cx/smartag/data/wo-registry.jsonl")


def rows(p):
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def is_closed_entry(c):
    """复算纠正（qa-chenzhenggu 独立复算 2026-10-09 23:59）：
    closes.jsonl 真源用 status/closure_evidence，不是 action=close。
    旧判据 `action=="close"` 恒为假 ⇒ 覆盖脚本与 closure-stats 不自洽。
    与 smartag/scripts/closure-stats.py 判据保持一致。"""
    return bool(c.get("closure_evidence")) and (
        c.get("status") == "closed"
        or (c.get("action") == "close" and "status" not in c)
    )


def norm_doc(d):
    return urllib.parse.unquote(str(d or ""))


def main():
    ann = rows(ANN)
    by_key = {}
    for c in rows(CLOSES):
        if is_test_row(c):
            continue
        key = (norm_doc(c.get("doc")),
              c.get("target") if c.get("target") is not None else c.get("seq"))
        by_key.setdefault(key, []).append(c)
    closed = {k for k, cs in by_key.items() if is_closed_entry(cs[-1])}
    open_seqs = {a.get("seq") for a in ann
                 if (norm_doc(a.get("doc")), a.get("seq")) not in closed}
    wos = [r for r in rows(WO) if str(r.get("wo_id", "")).startswith("WO-REV-")]

    covered = set()
    missing_draft = []
    unmarked = []
    for r in wos:
        covered.update(r.get("annotation_seqs") or [])
        dp = r.get("draft_path")
        if not dp or not pathlib.Path(dp).exists():
            missing_draft.append(r["wo_id"])
        else:
            txt = pathlib.Path(dp).read_text(encoding="utf-8")
            if "待总裁确认闭环" not in txt and "待总裁闭环" not in txt:
                unmarked.append(r["wo_id"])

    uncovered = sorted(open_seqs - covered)
    print(f"未闭环批注 {len(open_seqs)} · WO-REV {len(wos)} · 覆盖 {len(covered & open_seqs)}")
    if uncovered:
        print("未覆盖批注:", uncovered)
    if missing_draft:
        print("无草稿 WO:", missing_draft)
    if unmarked:
        print("未标注待总裁闭环:", unmarked)
    ok = not uncovered and not missing_draft and not unmarked
    print("覆盖对账:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
