#!/usr/bin/env python3
"""
从 git 历史提取 verdict（2026-10-05）
=====================================
vcompany 的 dispatch-check 提交里已经包含判定：
  [WO-DEV-NEURO-F7-PERF] dispatch-check: exec PASS / exec FAIL
这些就是真实的质量信号，只是没有结构化。本脚本把它们落到 verdicts.log.jsonl。

用法：
  python3 tools/cog-verdict-from-git.py --repo /home/cx/vcompany
"""
import argparse
import json
import re
import subprocess
from datetime import datetime, timezone

OUT = "/home/cx/dptest/reviews-site/data/verdicts.log.jsonl"
PAT = re.compile(r"\[([A-Z0-9-]+)\].*?(PASS|FAIL|NO-GO|EXEC PASS|exec PASS|exec FAIL)", re.I)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default="/home/cx/vcompany")
    ap.add_argument("--limit", type=int, default=500)
    a = ap.parse_args()
    out = subprocess.run(["git", "log", f"--max-count={a.limit}", "--format=%H|%ad|%s", "--date=iso"],
                         cwd=a.repo, capture_output=True, text=True).stdout
    recs = []
    for line in out.splitlines():
        h, date, subject = line.split("|", 2)
        m = PAT.search(subject)
        if not m:
            continue
        wo = m.group(1)
        v = m.group(2).upper()
        verdict = "pass" if "PASS" in v else "fail"
        recs.append({"wo_id": wo, "verdict": verdict, "by_ag": "dispatch-check",
                     "evidence": subject, "commit": h[:10], "ts": date, "source": "git"})
    with open(OUT, "w", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    by_wo = {}
    for r in recs:
        by_wo.setdefault(r["wo_id"], []).append(r["verdict"])
    print(f"提取 {len(recs)} 条 verdict，覆盖 {len(by_wo)} 个 WO")
    for wo, vs in sorted(by_wo.items()):
        fails = vs.count("fail")
        print(f"  {wo:32} pass={vs.count('pass')} fail={fails}  返工率={fails/max(1,len(vs))*100:.0f}%")


if __name__ == "__main__":
    main()
