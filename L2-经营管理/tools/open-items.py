#!/usr/bin/env python3
# tools/open-items.py — 评审批注闭环台账（机械口径，不代答、不自签）
#
# 口径复算（2026-10-10）：closes.jsonl 有两类行——
#   1) 处置行（无 action，带 disposition/verified_by_ag/residual_risk）
#   2) 总裁动作行（action=close|reopen，带 status）
# 旧口径只看 action=='close'，把 39 条处置行全部忽略，导致「未闭环」恒为 43。
# 本脚本按 seq 聚合，取时间序最后一条，并把缺口类型机械分类。
#
# 用法: python3 tools/open-items.py [--out reports/open-items.json]
import datetime, json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from closes_test_flag import is_test_row

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

DATA = "/home/cx/dptest/reviews-site/data"

GAP_RULES = [
    (r"待VP|签字|未签", "签字缺口"),
    (r"待补证据|未复跑|复跑结果|未实测|判据未通过|结果不", "证据缺口"),
    (r"口径|等效语义|字面判据", "口径缺口"),
    (r"驳回|未落实", "未落实"),
    (r"采纳|已落实|已补齐|已回改|已交付", "材料缺口（已落实待确认）"),
]

# doc → 责任席（机械映射，真源 ag-capability-registry.json 的 capability 域）
OWNER = {
    "01-OR-list": "需求席 chenzhengluo",
    "01-OR-list-merged": "需求席 chenzhengluo",
    "01-concept": "MKT 席 gemini",
    "02-需求分析": "需求席 chenzhengluo",
    "03-领域架构": "领域架构席 chenzhengqi",
    "04-方案与成本": "领域架构席 chenzhengqi",
    "05-TR2-分解表": "需求席 chenzhengluo",
    "PLAN-%E7%9B%AE%E5%BD%95%E4%B8%8E%E5%88%86%E6%94%AF%E7%AD%96%E7%95%A5": "SYSENG 席 chenfansi",
    "IPD角色与AG分工": "VP chenxiaoliu",
    "TR2-IPD-review-package": "文档席 kimi-writer",
    "verdict-T02": "文档席 kimi-writer",
    "TR3-换型判定": "QA 席 chenzhengse",
    "subagent-backends": "ENG 席 chenxiaojiu",
    "smartag-TR1": "PM 席 chenxiaojiu",
    "REVIEW-TR1": "QA 席 chenzhengse",
}


def rows(p):
    out = []
    for line in open(p, encoding="utf-8"):
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except Exception:
                pass
    return out


def gap_class(seq, hist, disposition):
    """口径复算：撤销类缺口按「谁签的闭环、谁撤销」判定，不靠 revert_note 字面。"""
    pres_closed = any(c.get("status") == "closed" and str(c.get("by") or "") in ("总裁", "president")
                      for c in hist)
    reopened = any(c.get("action") == "reopen" for c in hist)
    if pres_closed and reopened:
        return "闭环有效性缺口（总裁闭环被撤销，需重新确认）"
    if reopened:
        return "闭环有效性缺口（撤销待复核）"
    if disposition:
        return gap_type(disposition)
    return "无处置记录"


def gap_type(disposition):
    d = str(disposition or "")
    for pat, label in GAP_RULES:
        if re.search(pat, d):
            return label
    return "未分类"


def main():
    ap = _UP()
    ap.add_argument("--out", default="/home/cx/dptest/reports/open-items.json")
    args = ap.parse_args()

    ann = rows(os.path.join(DATA, "annotations.jsonl"))
    closes = rows(os.path.join(DATA, "closes.jsonl"))
    replies = rows(os.path.join(DATA, "replies.jsonl"))

    # 按 target/seq 聚合处置，取时间序最后一条
    disp = {}
    reopen = {}
    history = {}
    for c in closes:
        if is_test_row(c):
            continue
        key = c.get("target") if c.get("target") is not None else c.get("seq")
        history.setdefault(key, []).append(c)
        if c.get("action") == "reopen":
            reopen[key] = c
        disp[key] = c

    replied = {}
    for r in replies:
        key = r.get("target") if r.get("target") is not None else r.get("seq")
        if key is not None:
            replied[key] = r

    wo_for_seq = {}
    wo_path = "/home/cx/smartag/data/wo-registry.jsonl"
    if os.path.exists(wo_path):
        for w in rows(wo_path):
            for s in (w.get("annotation_seqs") or []):
                wo_for_seq[s] = w.get("wo_id")
    draft_files = {}
    draft_seqs = set()
    rdir = "/home/cx/dptest/docs/cog/replies"
    if os.path.isdir(rdir):
        for f in os.listdir(rdir):
            if f.endswith(".md"):
                draft_files[f[:-3]] = f
                try:
                    txt = open(os.path.join(rdir, f), encoding="utf-8").read()
                    for m in re.findall(r"seq\s+(\d+)|#(\d+)", txt):
                        draft_seqs.add(int(m[0] or m[1]))
                except Exception:
                    pass

    items = []
    for a in ann:
        seq = a.get("seq")
        d = disp.get(seq, {})
        disposition = d.get("disposition")
        status = d.get("status")
        r = reopen.get(seq, {})
        owner = OWNER.get(a.get("doc"), "未映射")
        items.append({
            "seq": seq,
            "doc": a.get("doc"),
            "anchor": a.get("anchor"),
            "severity": a.get("severity"),
            "proposer": a.get("proposer"),
            "text": (a.get("text") or "")[:400],
            "owner_seat": owner,
            "disposition": disposition,
            "verified_by_ag": d.get("verified_by_ag"),
            "residual_risk": d.get("residual_risk"),
            "latest_action": d.get("action"),
            "latest_status": status,
            "reopened_by": r.get("by"),
            "reopen_reason": r.get("revert_note"),
            "has_reply": seq in replied,
            "wo": wo_for_seq.get(seq),
            "draft_exists": seq in draft_seqs,
            "gap_type": gap_class(seq, history.get(seq, []), disposition),
            "next_action": ("总裁本人确认" if r else
                            ("补复算证据" if not d.get("closure_evidence") else "待答复")),
            "closed": status == "closed",
        })

    open_items = [i for i in items if not i["closed"]]
    gaps = {}
    for i in open_items:
        gaps[i["gap_type"]] = gaps.get(i["gap_type"], 0) + 1

    out = {
        "generated": datetime.datetime.now().astimezone().isoformat(),
        "total_annotations": len(ann),
        "closed": len(items) - len(open_items),
        "open": len(open_items),
        "gap_breakdown": gaps,
        "items": open_items,
    }
    json.dump(out, open(args.out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump(out, open(os.path.join(DATA, "open-items.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(f"批注 {len(ann)}｜闭环 {out['closed']}｜未闭环 {out['open']}")
    for k, v in sorted(gaps.items(), key=lambda x: -x[1]):
        print(f"  {k}: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
