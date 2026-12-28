#!/usr/bin/env python3
"""0436 ② 存量裸 R-0xx 引用审计：只标注，不重写 append-only 历史。"""
import json
import re
import datetime
import collections
import os

BASE = "/home/cx/dptest"
MAP = f"{BASE}/reports/rules-restore-20261123.json"
FILES = [
    f"{BASE}/data/task-registry.jsonl",
    f"{BASE}/reports/pending-format-fix.jsonl",
    f"{BASE}/reports/provenance-sidecar.jsonl",
]
PAT = re.compile(r"(?<![A-Za-z0-9_-])R-\d{3}(?![0-9])")
WO_PAT = re.compile(r"WO-[A-Z0-9-]*R-\d{3}")
CUT = "2026-11-23"
# 已按引用语义标注的任务级 context（append-only note 事件）
OVERRIDES = {
    "data/task-registry.jsonl": {
        "R-013": "current",  # TSK-DEL-REQ-REQ-005 test_cases 的 0433 页面示例
        "R-019": "parent", "R-020": "parent", "R-022": "parent",
    }
}
ANNOTATIONS = {
    "R-013": [{"task_id": "TSK-DEL-REQ-REQ-005", "event_seq": 7, "context": "current"}],
    "R-019": [{"task_id": "TSK-DEC-20261145", "event_seq": 8, "context": "parent"},
              {"task_id": "TSK-DEC-20261156", "event_seq": 7, "context": "parent"},
              {"task_id": "TSK-DEL-20261147", "event_seq": 8, "context": "parent"}],
    "R-020": [{"task_id": "TSK-DEL-20261147", "event_seq": 8, "context": "parent"}],
    "R-022": [{"task_id": "TSK-DEC-20261145", "event_seq": 8, "context": "parent"}],
}


def rec_meta(path, line):
    try:
        r = json.loads(line)
    except Exception:
        return {}
    if not isinstance(r, dict):
        return {}
    return r


def main():
    m = json.load(open(MAP, encoding="utf-8"))
    amb = m.get("ambiguous_ids", {})
    cur = m.get("current_to_final", {})
    par = m.get("parent_to_final", {})
    entries = {}
    excluded = {}
    for path in FILES:
        rel = os.path.relpath(path, BASE)
        if not os.path.exists(path):
            continue
        ex_wo = ex_rule = ex_prefix = 0
        for ln, line in enumerate(open(path, encoding="utf-8", errors="replace"), 1):
            ex_wo += len(WO_PAT.findall(line))
            # R-202 是 R-20261181 的前缀，不是 R-0xx
            ex_prefix += len(re.findall(r"R-\d{3}(?=\d)", line))
            ids = PAT.findall(line)
            ex_rule += len(ids)
            if not ids:
                continue
            r = rec_meta(path, line)
            ts = str(r.get("created_ts") or r.get("ts") or r.get("updated_ts") or "")[:10]
            title = str(r.get("title") or r.get("id") or "")
            for rid in set(ids):
                e = entries.setdefault(rid, {"id": rid, "files": {}, "occurrences": 0})
                e["files"].setdefault(rel, []).append(ln)
                e["occurrences"] += len([x for x in ids if x == rid])
                e.setdefault("_meta", []).append({"file": rel, "line": ln, "ts": ts, "title": title})
        excluded[rel] = {"rule_id_hits": ex_rule, "wo_prefix_hits": ex_wo, "r202_prefix_hits": ex_prefix}

    out = []
    for rid in sorted(entries):
        e = entries[rid]
        cand = sorted({amb[rid]["current"], amb[rid]["parent"]}) if rid in amb else []
        ambiguous = bool(cand)
        ctx_by_file = {}
        for f in e["files"]:
            if f in OVERRIDES and rid in OVERRIDES[f]:
                ctx_by_file[f] = OVERRIDES[f][rid]
                continue
            dates = [x["ts"] for x in e["_meta"] if x["file"] == f and x["ts"]]
            if ambiguous:
                ctx_by_file[f] = "parent" if (dates and max(dates) < CUT) else None
            else:
                ctx_by_file[f] = "current" if rid in cur else ("parent" if rid in par else None)
        vals = {v for v in ctx_by_file.values() if v}
        if not ambiguous:
            ctx = "current" if rid in cur else ("parent" if rid in par else None)
        elif len(vals) == 1:
            ctx = vals.pop()
        elif len(vals) > 1:
            ctx = "mixed"
        else:
            ctx = None
        if ambiguous:
            reason = "二义；按文件分别给 context（task-registry 已按引用语义标注，pending 历史=parent）"
        else:
            reason = "非二义：仅 current 命中" if rid in cur else ("仅 parent 命中" if rid in par else "未知 id")
        out.append({
            "id": rid, "files": e["files"], "occurrences": e["occurrences"],
            "ambiguous": ambiguous, "candidates": cand,
            "context_by_file": ctx_by_file,
            "suggested_context": ctx, "reason": reason,
            "annotations": ANNOTATIONS.get(rid, []),
        })
    report = {
        "generated_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_map": os.path.relpath(MAP, BASE),
        "files_scanned": [os.path.relpath(p, BASE) for p in FILES if os.path.exists(p)],
        "excluded": excluded,
        "false_positive_note": "provenance-sidecar 的 15 个命中是 WO-TR2-SR-006 这类工单号；R-202 是 R-20261181 的前缀，均按规则 id 词法边界排除。",
        "entries": out,
        "summary": {
            "distinct_rule_ids": len(out),
            "ambiguous": sum(1 for x in out if x["ambiguous"]),
            "unambiguous": sum(1 for x in out if not x["ambiguous"]),
        },
    }
    p = f"{BASE}/reports/rules-bare-id-audit-20261123.json"
    open(p, "w", encoding="utf-8").write(json.dumps(report, ensure_ascii=False, indent=1) + "\n")
    print(f"wrote {p}: distinct={len(out)} ambiguous={report['summary']['ambiguous']}")
    print("excluded", excluded)


if __name__ == "__main__":
    main()
