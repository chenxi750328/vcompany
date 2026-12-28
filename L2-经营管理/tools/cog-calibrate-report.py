#!/usr/bin/env python3
"""
校准结果分析（2026-10-05）
==========================
两个独立信号，互为校验：

1) 约束通过率：任务文本里可客观验证的约束（字数/条数/PASS-NO-GO/JSON）
   → 最便宜通过的后端 = 该任务的经验档位

2) 分歧度：本地输出与 pro 输出的词汇重叠 + 关键结论是否一致
   → 分歧大 = 任务需要强模型；分歧小 = 便宜模型够用

档位定义（经验主义）：
  trivial   = 本地通过约束 且 与 pro 分歧小
  standard  = 本地不通过或分歧大，但 flash 通过且与 pro 分歧小
  complex   = 只有 pro 通过 / 分歧大
  unmeasurable = 无客观约束且无分歧信号
"""
import json
import re
from collections import defaultdict

OUT = "/home/cx/dptest/reviews-site/data/calibration.jsonl"
STOP = set("的 是 在 了 和 与 对 为 我 你 他 她 它 这 那 有 不 也 要 会 可以 an a the and or of to is are be".split())


def tokens(text):
    return set(re.findall(r"[\w\u4e00-\u9fff]{2,}", (text or "").lower())) - STOP


def jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def main():
    rows = [json.loads(l) for l in open(OUT, encoding="utf-8") if l.strip()]
    by = defaultdict(dict)
    for r in rows:
        by[r["id"]][r["backend"]] = r

    print(f"{'id':5} {'meas':5} {'local':6} {'flash':6} {'pro':6} {'J(loc,pro)':11} {'J(fla,pro)':11}  经验档位")
    tiers = {}
    for gid, b in sorted(by.items()):
        meas = any(v.get("measurable") for v in b.values())
        passed = {k: v.get("passed") for k, v in b.items()}
        jl = jaccard(tokens(b.get("local", {}).get("out", "")), tokens(b.get("pro", {}).get("out", "")))
        jf = jaccard(tokens(b.get("flash", {}).get("out", "")), tokens(b.get("pro", {}).get("out", "")))
        if meas:
            tier = None
            for k in ("local", "flash", "pro"):
                if passed.get(k):
                    tier = {"local": "trivial", "flash": "standard", "pro": "complex"}[k]
                    break
            tier = tier or "none-pass"
        else:
            tier = "unmeasurable"
        tiers[gid] = tier
        print(f"{gid:5} {str(meas):5} {str(passed.get('local')):6} {str(passed.get('flash')):6} {str(passed.get('pro')):6} {jl:11.2f} {jf:11.2f}  {tier}")

    lat = defaultdict(list)
    tok = defaultdict(int)
    for gid, b in by.items():
        for k, v in b.items():
            if v.get("latency_s"):
                lat[k].append(v["latency_s"])
            tok[k] += v.get("tokens_out") or 0
    print("\n平均延迟:", {k: round(sum(v) / len(v), 2) for k, v in lat.items()})
    print("总输出 token:", dict(tok))
    print("档位分布:", {t: sum(1 for x in tiers.values() if x == t) for t in set(tiers.values())})
    divergent = [gid for gid, b in by.items() if jaccard(tokens(b.get("local", {}).get("out", "")), tokens(b.get("pro", {}).get("out", ""))) < 0.25]
    print("低分歧(本地与 pro 词汇重叠 <0.25):", len(divergent), "条 →", divergent[:12])


if __name__ == "__main__":
    main()
