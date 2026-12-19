#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""追溯覆盖率（task↔commit 双向）—— TSK-DEL-0572。

★ 为什么是"覆盖率 + 抽样"而不是"断/没断"：
  这张卡的原判据是「台账里 `commit`/`sha` 键的行数 = 0 ⇒ 链路完全断」。
  但台账顶层**从来没有**这两个键（VP 14:16 实测 0 行，我 18:40 复算仍是 0 行）——
  ⇒ 那句话按字面**永远成立、永远没有信息量**，它测的是键名，不是链路。
  真字段是 `commits[]`（数组，元素 `{sha, short, subject, …}`），而卡自己的交付（d8d1a7a0）
  已经让写入端开始 append 它 ⇒ "0 vs 非 0"这个判据在它落地那一刻就失效了。
  ⇒ 判据换成**覆盖率 + 可重跑**：写死快照数的判据，几小时后必然过期（见下"时刻敏感"）。

★ 时刻敏感（本次实测，同一判据两个时刻两个答案）：
  14:16(c-?) 46/1497 卡 = 3.1%、行 447、distinct sha 331、git 5554、trailer 447
  18:40(本件) 60/1517 卡 = 4.0%、行 556、distinct sha 427、git 5826、trailer 592
  ⇒ 任何"覆盖率 = 3.1%"的句子都必须在同一屏带时刻，否则它是**一次观测**被当成**一个属性**。

口径：
  task→commit：抽取 status∈{closed,done,verified} 的卡（末行胜去重），看末行 `commits[]` 是否非空
  commit→task：抽取 git 全历史 commit，看 `Task: ` trailer 指向的 id 是否在台账里**存在**
  抽样用固定 seed ⇒ 同一 seed 任何时候抽到同一批（可复跑），不同 seed 用来验"不是挑出来的"。
rc：0 两侧都达标｜3 有 FINDINGS（覆盖率低于阈值）｜4 样本为空 ⇒ 不可判（不是 0）
"""
import argparse
import json
import os
import random
import re
import subprocess
import sys
import datetime

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(BASE, "data", "task-registry.jsonl")
TERMINAL = {"closed", "done", "verified"}
TRAILER_RE = re.compile(r"(?m)^Task:\s*(\S+)")


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def load_cards(path):
    last = {}
    rows = 0
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rows += 1
            try:
                r = json.loads(line)
            except Exception:                                        # noqa: BLE001
                continue
            if r.get("id"):
                last[r["id"]] = r
    return rows, last


def has_commits(card):
    v = card.get("commits")
    return bool([c for c in v if isinstance(c, dict) and c.get("sha")]) if isinstance(v, list) else False


def git(args):
    return subprocess.run(["git"] + args, cwd=BASE, capture_output=True, text=True, timeout=1800).stdout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=20261129)
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--task-min", type=float, default=0.60, help="task→commit 覆盖率下限")
    ap.add_argument("--commit-min", type=float, default=0.60, help="commit→task 覆盖率下限")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    rows, cards = load_cards(LEDGER)
    rnd = random.Random(a.seed)

    # ---- task → commit ----
    term = sorted(k for k, v in cards.items() if str(v.get("status") or "").strip() in TERMINAL)
    t_sample = rnd.sample(term, min(a.n, len(term))) if term else []
    t_hit = [k for k in t_sample if has_commits(cards[k])]
    t_rate = (len(t_hit) / len(t_sample)) if t_sample else None

    # ---- commit → task ----
    shas = [l for l in git(["rev-list", "--max-count=8000", "HEAD"]).splitlines() if l.strip()]
    c_sample = rnd.sample(shas, min(a.n, len(shas))) if shas else []
    c_hit = []
    if c_sample:
        body = git(["show", "-s", "--format=%H%x00%B%x00", *c_sample])
        parts = [p for p in body.split("\x00") if p.strip()]
        pairs = list(zip(parts[0::2], parts[1::2]))
        for sha, msg in pairs:
            m = TRAILER_RE.search(msg or "")
            if m and m.group(1) in cards:
                c_hit.append(sha)
    c_rate = (len(c_hit) / len(c_sample)) if c_sample else None

    # 全量事实（只作背景，不当判据：它们是快照，几小时就过期）
    ctx = {
        "rows": rows,
        "cards": len(cards),
        "cards_with_commits": sum(1 for v in cards.values() if has_commits(v)),
        "git_commits": len(shas),
        "git_with_task_trailer": len(git(["log", "--max-count=8000", "--format=%H%x00%B%x00", "HEAD"]).split("Task: ")) - 1,
    }
    out = {"measured_at": now(), "seed": a.seed, "n": a.n,
           "task_to_commit": {"sample": len(t_sample), "hit": len(t_hit), "rate": t_rate},
           "commit_to_task": {"sample": len(c_sample), "hit": len(c_hit), "rate": c_rate},
           "thresholds": {"task_min": a.task_min, "commit_min": a.commit_min},
           "context": ctx, "domain": {"ledger": os.path.relpath(LEDGER, BASE), "sampling": "seeded random"}}

    if not t_sample or not c_sample:
        out["rc"] = 4
        out["verdict"] = "E_NOT_MEASURED（样本为空 ⇒ 不可判，不是 0）"
    else:
        bad = []
        if t_rate < a.task_min:
            bad.append("task→commit %.1f%% < %.0f%%" % (100 * t_rate, 100 * a.task_min))
        if c_rate < a.commit_min:
            bad.append("commit→task %.1f%% < %.0f%%" % (100 * c_rate, 100 * a.commit_min))
        out["rc"] = 3 if bad else 0
        out["verdict"] = ("FINDINGS：" + "；".join(bad)) if bad else "PASS"

    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print("追溯覆盖率｜measured_at=%s｜seed=%d n=%d" % (out["measured_at"], a.seed, a.n))
        for k, name in (("task_to_commit", "task→commit"), ("commit_to_task", "commit→task")):
            s = out[k]
            print("  %-12s 样本 %4d 命中 %4d ⇒ **%s**"
                  % (name, s["sample"], s["hit"], "—" if s["rate"] is None else "%.1f%%" % (100 * s["rate"])))
        print("  背景（**快照，不是判据**）：台账 %d 行 / %d 卡 / 带 commits[] 卡 %d；git %d commit"
              % (ctx["rows"], ctx["cards"], ctx["cards_with_commits"], ctx["git_commits"]))
        print("  阈值：task ≥ %.0f%%｜commit ≥ %.0f%% ⇒ %s"
              % (100 * a.task_min, 100 * a.commit_min, out["verdict"]))
        print("  复跑：python3 tools/trace-coverage.py --seed %d --n %d" % (a.seed, a.n))
    return out["rc"]


if __name__ == "__main__":
    sys.exit(main())
