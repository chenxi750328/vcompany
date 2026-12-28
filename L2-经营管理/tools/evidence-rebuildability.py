#!/usr/bin/env python3
"""证据可重建性标注检查（第七类边界：可重建性）。

陈正齐 2026-12-02 08:15：可重建证据 ⇒ 复核=重跑；一次性证据 ⇒ 复核=采信或重做，没有中间态。
未标注的读者会以为自己能验，实际验不了 —— 比不标更坏。

判据：证据串里必须出现「可重建」或「一次性」；标「一次性」时必须同时给「代价=…」。
用法：--text "证据串" ｜ --task TSK-… --case i（读 cases_checked[i].evidence_ref）｜ --self-test
"""
import argparse, json, re, sys

LEDGER = "/home/cx/dptest/data/task-registry.jsonl"


def judge(text):
    miss = []
    rebuild = "可重建" in text
    oneshot = "一次性" in text
    if not rebuild and not oneshot:
        miss.append("缺可重建性标注（可重建 / 一次性）")
    if oneshot and not re.search(r"代价[= ：]", text):
        miss.append("标「一次性」必须给重做代价（代价=几次调用/多少配额/要不要起实例）")
    return (not miss), miss


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--text"); ap.add_argument("--task"); ap.add_argument("--case", type=int)
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        cases = [("正例 可重建", "证据 x ｜ 可重建（脚本可重跑）", True),
                 ("正例 一次性+代价", "证据 y ｜ 一次性（代价=2 次调用 + 配额 1/6）", True),
                 ("负控 无标注", "证据 z ｜ http=500 / http=200", False),
                 ("负控 一次性无代价", "证据 w ｜ 一次性", False)]
        bad = [n for n, t, w in cases if judge(t)[0] != w]
        for n, t, w in cases:
            ok, miss = judge(t)
            print(("  ✅ " if ok == w else "  ❌ ") + "%s ⇒ 齐=%s（应 %s）缺=%s" % (n, ok, w, miss))
        print("SELFTEST: %s（正例 2 / 负控 2）" % ("PASS" if not bad else "FAIL %s" % bad))
        return 0 if not bad else 1
    text = a.text or ""
    if a.task and a.case is not None:
        rows = [json.loads(l) for l in open(LEDGER, encoding="utf-8") if l.strip()]
        rec = [r for r in rows if r.get("id") == a.task][-1]
        ck = (rec.get("cases_checked") or [])
        text = (ck[a.case].get("evidence_ref") or "") if a.case < len(ck) else ""
    ok, miss = judge(text)
    print("RESULT: %s ｜ %s" % ("PASS" if ok else "FAIL", "；".join(miss) if miss else "已标注"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
