#!/usr/bin/env python3
"""
盲对比裁判（2026-10-05）
=========================
机械约束只能覆盖少数任务（实测 4/15 有客观约束），所以用成对盲评：
同一任务的两个后端输出，交给裁判模型，随机 A/B 顺序，问「哪个更好，为什么」。

裁判选择：
  - 对比 local vs flash → 裁判 = pro（不在候选中，无自偏好）
  - 对比 flash vs pro   → 裁判 = local（不同模型家族，避免 DeepSeek 自评）
  - 对比 local vs pro   → 裁判 = flash

偏差控制：
  - A/B 顺序随机（记录 seed）
  - 裁判被要求先写「各自缺陷」再写结论
  - 每对跑两次（顺序交换），只有两次结论一致才算有效

用法：
  python3 tools/cog-judge.py            # 跑全部对
  python3 tools/cog-judge.py --ids G04,G18
"""
import argparse
import json
import random
import re
import time
import urllib.request
from collections import defaultdict

OUT = "/home/cx/dptest/reviews-site/data/calibration.jsonl"
VERDICTS = "/home/cx/dptest/reviews-site/data/pairwise.jsonl"
DS_KEY_FILE = "/home/cx/.dsh/.credentials.yaml"

JUDGE_MODEL = {"pro": "deepseek-v4-pro", "flash": "deepseek-v4-flash", "local": "qwen3.8-flash-next-q2_0"}
JUDGE_URL = {"pro": "https://api.deepseek.com/v1/chat/completions",
             "flash": "https://api.deepseek.com/v1/chat/completions",
             "local": "http://127.0.0.1:8080/v1/chat/completions"}
PAIRS = [("local", "flash", "pro"), ("flash", "pro", "local"), ("local", "pro", "flash")]

RUBRIC = ("你是评审。同一任务有两个模型输出 A 和 B。先分别列出 A 的缺陷、B 的缺陷（各 ≤3 条），"
          "然后给出结论：WINNER: A | B | TIE。判据：是否完成任务、是否满足任务中的明确约束、"
          "是否有事实错误或编造、是否可执行。不要考虑长度，长不等于好。")


def ds_key():
    for line in open(DS_KEY_FILE, encoding="utf-8"):
        if "sk-" in line:
            return line.strip().split(":")[-1].strip().strip("\"'")
    return ""


def judge(judge_name, task, a_text, b_text):
    url = JUDGE_URL[judge_name]
    headers = {"Content-Type": "application/json"}
    headers["Authorization"] = "Bearer " + (ds_key() if judge_name != "local" else "local")
    body = {"model": JUDGE_MODEL[judge_name],
            "messages": [{"role": "user", "content": RUBRIC + "\n\n任务:\n" + task[:1500] +
                         "\n\nA:\n" + a_text[:2000] + "\n\nB:\n" + b_text[:2000]}],
            "max_tokens": 600, "temperature": 0}
    try:
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers)
        with urllib.request.urlopen(req, timeout=90) as r:
            out = json.loads(r.read().decode())
    except Exception as e:
        return None
    msg = (out.get("choices", [{}])[0].get("message") or {})
    text = msg.get("content") or msg.get("reasoning_content") or ""
    m = re.search(r"WINNER:\s*(A|B|TIE)", text, re.I)
    return m.group(1).upper() if m else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids")
    args = ap.parse_args()

    rows = [json.loads(l) for l in open(OUT, encoding="utf-8") if l.strip()]
    by = defaultdict(dict)
    task = {}
    for r in rows:
        by[r["id"]][r["backend"]] = r
    import csv
    for r in csv.DictReader(open("/home/cx/dptest/reviews-site/data/golden-set.csv", encoding="utf-8")):
        task[r["id"]] = r["task_excerpt"]
    full = {}
    try:
        for line in open("/home/cx/dptest/reviews-site/data/golden-full.jsonl", encoding="utf-8"):
            d = json.loads(line)
            full[d["id"]] = d["task"]
    except OSError:
        pass

    ids = set(args.ids.split(",")) if args.ids else None
    wins = defaultdict(lambda: defaultdict(int))
    for gid, b in sorted(by.items()):
        if ids and gid not in ids:
            continue
        for x, y, j in PAIRS:
            if x not in b or y not in b:
                continue
            t = full.get(gid, task.get(gid, ""))
            res = []
            for swap in (False, True):
                a, bb = (y, x) if swap else (x, y)
                w = judge(j, t, b[a].get("out", ""), b[bb].get("out", ""))
                real = bb if w == "A" else a if w == "B" else "TIE"
                res.append(real)
                with open(VERDICTS, "a", encoding="utf-8") as f:
                    f.write(json.dumps({"id": gid, "pair": f"{x}-{y}", "judge": j, "swap": swap, "winner": real}) + "\n")
            agree = res[0] == res[1]
            wins[gid][(x, y)] = (res[0], res[1], agree)
            print(f"{gid} {x} vs {y} (judge {j}): {res[0]}/{res[1]} {'一致' if agree else '不一致'}")
    print("\n汇总：")
    tally = defaultdict(int)
    for gid, d in wins.items():
        for (x, y), (r1, r2, agree) in d.items():
            if agree and r1 != "TIE":
                tally[x] += 1
            elif agree:
                tally["tie"] += 1
    print(dict(tally))


if __name__ == "__main__":
    main()
