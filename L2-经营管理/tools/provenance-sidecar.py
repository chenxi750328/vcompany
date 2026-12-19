#!/usr/bin/env python3
"""provenance-sidecar.py — §15 主体落痕的机读真源（append-only 侧车，不改历史账本）。

复算根因：wo-registry.jsonl 的 created_by 全空（63/63），qa-defect-log.jsonl 的
found_by_ag 署名为未注册席（ipd-qa-reviewer ×50）。历史行不可重写 ⇒ 落痕走侧车。

判据：
  A. 每个 WO 的「首次引入 commit」由 git pickaxe 复算，author 即建单主体落痕。
  B. 署名席是否在 ag-capability-registry.json（36 席）中 ⇒ 席合法性。
  C. 编排者集合 ORCH ⇒ 建单主体不合规（§15）。

用法: python3 tools/provenance-sidecar.py
落格: reports/provenance-sidecar.jsonl（每行一条对象，append-only）
"""
import json
import pathlib
import subprocess
import datetime

WO = pathlib.Path("/home/cx/smartag/data/wo-registry.jsonl")
QA = pathlib.Path("/home/cx/smartag/data/qa-defect-log.jsonl")
REG = pathlib.Path("/home/cx/dptest/reviews-site/data/ag-capability-registry.json")
OUT = pathlib.Path("/home/cx/dptest/reports/provenance-sidecar.jsonl")
REPOS = ["/home/cx/dptest", "/home/cx/smartag"]
ORCH = {"陈小九", "chenxiaojiu", "陈小九-DP", "陈小九-QWFN", "陈小九-ENG"}


def rows(p):
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def first_commit(key):
    """git pickaxe：返回首次引入 key 的 (commit, author, date)。"""
    for repo in REPOS:
        r = subprocess.run(["git", "-C", repo, "log", "--reverse", "--format=%H|%an|%aI",
                            "-S", key], capture_output=True, text=True, timeout=30)
        if r.stdout.strip():
            h, a, d = r.stdout.strip().splitlines()[0].split("|")
            return {"repo": repo, "commit": h[:12], "author": a, "date": d}
    return None


def main():
    import _cli
    _cli.parse_args(prog="tools/provenance-sidecar.py", allowed=('--reverse',),
                    description="provenance-sidecar.py — §15 主体落痕的机读真源（append-only 侧车，不改历史账本）")
    seats = {e.get("ag") for e in json.loads(REG.read_text(encoding="utf-8")) if e.get("ag")}
    ts = datetime.datetime.now().astimezone().isoformat()
    out = []

    for w in rows(WO):
        wid = w.get("wo_id")
        fc = first_commit(wid)
        author = (fc or {}).get("author")
        out.append({
            "ts": ts, "kind": "wo", "id": wid,
            "created_by_ledger": w.get("created_by") or "",
            "first_commit_author": author,
            "first_commit": fc,
            "seat_registered": author in seats if author else False,
            "orchestrator": author in ORCH if author else False,
            "verdict": "不合规（编排者建单）" if author in ORCH else
                       ("不可追溯" if not author else "待独立席复核"),
        })

    for q in rows(QA):
        seat = q.get("found_by_ag") or ""
        out.append({
            "ts": ts, "kind": "qa", "id": q.get("defect_id") or q.get("seq") or "?",
            "seat": seat,
            "seat_registered": seat in seats,
            "orchestrator": seat in ORCH,
            "verdict": "署名席不在注册表 ⇒ 不能机械认为独立 AG" if seat and seat not in seats else "可复算",
        })

    OUT.write_text("\n".join(json.dumps(o, ensure_ascii=False) for o in out) + "\n",
                   encoding="utf-8")
    wo_bad = sum(1 for o in out if o["kind"] == "wo" and o["orchestrator"])
    wo_untrace = sum(1 for o in out if o["kind"] == "wo" and not o["first_commit_author"])
    qa_bad = sum(1 for o in out if o["kind"] == "qa" and o["seat"] and not o["seat_registered"])
    print(json.dumps({"rows": len(out), "wo_orchestrator": wo_bad,
                      "wo_untraceable": wo_untrace, "qa_unregistered_seat": qa_bad,
                      "out": str(OUT)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
