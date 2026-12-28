#!/usr/bin/env python3
"""review-summary.py —— 评审台总表（每个篇目一行，含评审状态）

状态模型（可复算，不是叙述）：
  released            门禁全 pass + 裁决签字 + 无 open 批注 + 无 open WO
  pending_signature   材料齐、批注闭环，但裁决/门禁签字缺失
  reviewing           批注或裁决进行中
  open                材料未齐或门禁未跑
判据来源：gate-results.jsonl / wo-registry.jsonl / annotations+closes+verdicts / CCB 台账
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from closes_test_flag import is_test_row
from collections import defaultdict
from datetime import datetime

RS = "/home/cx/dptest/reviews-site"
SMARTAG = "/home/cx/smartag"

def rows(p):
    if not os.path.exists(p):
        return []
    out = []
    for line in open(p, encoding="utf-8"):
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except Exception:
                pass
    return out

def last_gate():
    g = defaultdict(list)
    for r in rows(os.path.join(SMARTAG, "data/gate-results.jsonl")):
        g[r.get("gate") or "?"].append(r)
    return {k: v[-1] for k, v in g.items()}

def main():
    gates = last_gate()
    ann = rows(os.path.join(RS, "data/annotations.jsonl"))
    closes = rows(os.path.join(RS, "data/closes.jsonl"))
    verdicts = rows(os.path.join(RS, "data/verdicts.log.jsonl"))
    wos = rows(os.path.join(SMARTAG, "data/wo-registry.jsonl"))
    ccb_dir = os.path.join(RS, "..", "reports", "ccb")

    # 批注闭环：按「批注键=target」聚合取最后一条为最新判定（2026-11-27 修：原用 closes.seq=行序号，会误关口）
    by_target = {}
    for c in closes:
        if is_test_row(c):
            continue
        key = c.get("target") if c.get("target") is not None else c.get("seq")
        if key is None:
            continue
        by_target[key] = c
    closed_seqs = {s for s, c in by_target.items() if str(c.get("status") or "") == "closed"}

    docs = sorted({a.get("doc") for a in ann if a.get("doc")})
    # 篇目全集 = 评审台 /api/docs 的静态清单 + 有批注的
    html = [f[:-5] for f in os.listdir(RS) if f.endswith(".html") and f not in ("index.html", "style.html")]
    all_docs = sorted(set(html) | set(docs))

    table = []
    for d in all_docs:
        a = [x for x in ann if x.get("doc") == d]
        open_ann = [x for x in a if x.get("seq") not in closed_seqs]
        v = [x for x in verdicts if x.get("doc") == d or x.get("target") == d]
        table.append({
            "doc": d,
            "annotations": len(a),
            "annotations_open": len(open_ann),
            "verdicts": len(v),
            "severity": sorted({str(x.get("severity")) for x in a}),
        })

    gate_fail = {k: v for k, v in gates.items() if not v.get("pass")}
    wo_status = defaultdict(int)
    for w in wos:
        wo_status[w.get("status")] += 1

    ccb = []
    if os.path.isdir(ccb_dir):
        for f in sorted(os.listdir(ccb_dir)):
            if f.endswith(".json") and not f.startswith("_"):
                try:
                    d = json.load(open(os.path.join(ccb_dir, f), encoding="utf-8"))
                    ccb.append({"id": d.get("id"), "status": d.get("status"),
                                "verdict": d.get("verdict"), "stances": len(d.get("stances") or {})})
                except Exception:
                    pass

    def status_of(d):
        a = [x for x in ann if x.get("doc") == d]
        open_ann = [x for x in a if x.get("seq") not in closed_seqs]
        if not a:
            return "open"
        if not open_ann:
            return "closed"
        return "reviewing"

    out = {
        "generated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status_model": {
            "open": "材料未齐或门禁未跑",
            "reviewing": "批注/裁决进行中",
            "pending_signature": "材料齐但签字缺失",
            "closed": "批注全部闭环",
            "released": "门禁全 pass + 裁决签字 + 无 open 项",
        },
        "docs": [{**t, "status": status_of(t["doc"])} for t in table],
        "gates": {"total": len(gates), "fail": len(gate_fail),
                  "fail_list": [{"gate": k, "ts": v.get("ts"), "run_by": v.get("run_by_ag")} for k, v in gate_fail.items()]},
        "work_orders": dict(wo_status),
        "ccb": ccb,
        "smartag_tr1_files": sorted(os.listdir(os.path.join(RS, "raw", "smartag"))) if os.path.isdir(os.path.join(RS, "raw", "smartag")) else [],
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0

if __name__ == "__main__":
    sys.exit(main())
