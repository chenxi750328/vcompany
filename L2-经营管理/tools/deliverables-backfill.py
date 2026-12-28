#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""deliverables-backfill.py —— 把"活干在 git 里、没记进台账"的交付物找出来（只出候选，不写台账）

总裁 2026-12-01T13:1x（原话）：「我怎么觉得你在胡扯啊，陈正飞难道没写代码，陈正齐难道没跑用例，陈方思没写设计文档？」
他质疑得对。实测：
  陈正飞名下 407 张卡只有 21 张（5%）填了 deliverables；陈正齐 36 张填 6 张；陈方思 79 张填 4 张。
  而 git log 里带卡号的提交 7,646 条中，**439 张未关卡的活已经在提交里做完了**（合计 4,026 条提交），
  台账 deliverables 却是空的 ⇒ **关单判据把真实交付物判成"不存在"**。
  例：TSK-DEL-0589 有 558 条提交提到它，status 仍 open。

所以问题不是"再派一次"，是**判据只读台账字段，而证据在 git**。

本件只做一件事：按卡号去 git 找提交，出"候选交付物"清单。
判据：
 - 只认 commit subject 里出现的 `TSK-<类>-<号>`（与真源同形），不做模糊匹配（模糊匹配 = 猜）
 - 候选**不写台账**（append-only 台账的写入必须由 owner/核验席确认，本件不代签）
 - 每条候选带 sha + date + subject 前 60 字，可点开核对
"""
import argparse, json, os, re, subprocess, sys, collections

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
OUT = os.path.join(ROOT, "reports", "deliverables-candidates.jsonl")
ID_RE = re.compile(r"TSK-[A-Z]+-[0-9A-Za-z]+")
TERM = {"closed", "canceled", "cancelled", "rejected", "withdrawn"}


def load_last(path):
    last = {}
    for line in open(path, encoding="utf-8", errors="replace"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        t = r.get("id") or r.get("task_id")
        if t:
            last[t] = r
    return last


def git_commits(since):
    out = subprocess.run(["git", "log", "--all", "--since", since,
                          "--pretty=format:%H\x09%ad\x09%s", "--date=short"],
                         capture_output=True, text=True, cwd=ROOT).stdout
    idx = collections.defaultdict(list)
    for line in out.splitlines():
        p = line.split("\t")
        if len(p) < 3:
            continue
        sha, date, subj = p[0], p[1], "\t".join(p[2:])
        for tid in set(ID_RE.findall(subj)):
            idx[tid].append({"sha": sha[:8], "date": date, "subject": subj[:60]})
    return idx


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2026-10-01")
    ap.add_argument("--apply", action="store_true", help="把候选写入 reports/deliverables-candidates.jsonl（仍不写台账）")
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    cards = load_last(REG)
    idx = git_commits(a.since)
    cands = []
    for tid, r in cards.items():
        if str(r.get("status") or "").lower() in TERM:
            continue
        if str(r.get("deliverables") or "").strip():
            continue
        cs = idx.get(tid) or []
        if not cs:
            continue
        cands.append({"task_id": tid, "owner_seat": r.get("owner_seat"), "status": r.get("status"),
                      "commits": len(cs), "sample": cs[:3]})
    cands.sort(key=lambda c: -c["commits"])
    if a.json:
        print(json.dumps(cands[: a.limit], ensure_ascii=False, indent=1))
        return 0
    print("[deliverables-backfill] 未关且台账 deliverables 为空的卡：%d 张" %
          sum(1 for r in cards.values() if str(r.get("status") or "").lower() not in TERM
              and not str(r.get("deliverables") or "").strip()))
    print("  其中 **git 里已有提交** 的候选：%d 张（合计 %d 条提交）" %
          (len(cands), sum(c["commits"] for c in cands)))
    for c in cands[: a.limit]:
        print("  %-16s 提交%-4d owner=%-13s status=%-10s 例 %s %s" % (
            c["task_id"], c["commits"], c["owner_seat"], c["status"],
            c["sample"][0]["sha"], c["sample"][0]["subject"][:40]))
    if a.apply:
        with open(OUT, "w", encoding="utf-8") as f:            # 候选件可重算，覆盖写；台账不动
            for c in cands:
                f.write(json.dumps(c, ensure_ascii=False) + "\n")
        print("[deliverables-backfill] 候选已写 %s（**未写台账**，须 owner/核验席确认）" % OUT)
    else:
        print("[deliverables-backfill] DRY-RUN：未写任何文件")
    return 0


if __name__ == "__main__":
    sys.exit(main())
