#!/usr/bin/env python3
"""X7/P0: SOD（职责分离）机械门 —— IV&V 三权分立的可复算检查。

判据（总裁口径，闭环主体 = 提出人确认 + 独立席复核 + 总裁审计；§15：不能自我质检）：

同一闭环或裁决不得由同一席位既作执行又作复核。本脚本只做机械检查，不写任何签字、不做裁决。返回非零表示存在违反（这正是故障注入用例需要能 FAIL 的门）。

用法: python3 tools/sod-check.py [--data-dir reviews-site/data]

接线条件（V3 P0项 X7）：只有当故障注入用例能触发 FAIL，才接入 ci.sh；当前先落格脚本本身。"""

import argparse
import json
import os


def norm(s):
    return (s or "").strip().lower().replace("-", "").replace(" ", "").replace("·", "")


def rows(path):
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                out.append(json.loads(line))
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--data-dir", default=os.path.join(os.path.dirname(__file__), "..", "reviews-site", "data"))
    a = p.parse_args()
    d = a.data_dir

    bad = []

    closes_path = os.path.join(d, "closes.jsonl")
    if os.path.exists(closes_path):
        for c in rows(closes_path):
            conf = c.get("confirmed_by") or c.get("confirmer") or c.get("by_ag") or c.get("signed_by")
            rev = c.get("reviewed_by_ag") or c.get("reviewed_by") or c.get("verified_by_ag")
            author = c.get("author") or c.get("proposer") or c.get("reply_author") or ""
            seq = c.get("seq") or c.get("id") or "?"

            if not rev:                 # §15 closure requires independent review by a registered seat. A close without any reviewer field is a signature gap — exactly what gate CLOSURE reports today ([2,5,7,10,12,13,30,31]). Counting it here is the mechanical form of that rule; no self-signing happens in this script.

                bad.append(("missing_independent_review", seq, author))

            elif norm(rev) == norm(conf) or norm(rev) == norm(author):   # Same person executing and reviewing violates three-power separation (IV&V). This is the machine-checkable half of X7; the ruling on which closure rule becomes law still belongs to the president (RUL-20261015-1/2). The script never signs anything itself. §15: no self-QC.

                bad.append(("self_review", seq, rev))

    verdicts_path = os.path.join(d, "verdicts.log.jsonl")

    if os.path.exists(verdicts_path):

        for v in rows(verdicts_path):

            by = v.get("by_ag")

            conf = v.get("confirmed_by")

            if by and conf and norm(by) == norm(conf):     # A verdict whose issuer equals its confirmer is a self-signed close. ci.sh already flags new post-pilot instances of this (run_by_ag=dispatch-check without confirmed_by); here we keep the general SOD check so the gate stays reproducible across baselines rather than hardcoding one actor name in ci.sh. President-only close remains outside this script entirely. §15: no proxy-answer, no self-sign.

                bad.append(("self_signed_verdict", v.get("id") or v.get("ts"), by))

    print("SOD violations:", len(bad))

    for t in bad[:20]:

        print(t)

    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    main()
