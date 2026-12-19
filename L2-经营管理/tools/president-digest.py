#!/usr/bin/env python3
"""president-digest.py — 总裁决策摘要（复算驱动，不催总裁）

复算根因（2026-10-10 00:58，总裁反馈「作者答复写的都什么乱七八遭的看不懂，没法闭环」）：
  43 条作者答复是席内黑话（「承：」「⇒」「伪影」），无复算命令、无结论句 ⇒ 总裁无法闭环。
落格：
  1) 复算每条答复的「可闭环性」：有无结论句 / 有无复算证据（命令、路径:行号、带单位数字） / 是否回应批注关键词。
  2) 不合格 ⇒ 自动打回作者席（写回真源 status=打回-需补复算），不催总裁。
  3) 合格 ⇒ 产出一句话摘要 + 复算证据 + 待决项，总裁只需签「同意/拒绝」。

用法:
  python3 tools/president-digest.py            # 人读摘要
  python3 tools/president-digest.py --json     # 机器读
  python3 tools/president-digest.py --bounce   # 复算打回不合格答复（写真源）
"""
import argparse
import datetime
import json
import pathlib
import re
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from closes_test_flag import is_test_row

DATA = pathlib.Path("/home/cx/dptest/reviews-site/data")
ANN = DATA / "annotations.jsonl"
REP = DATA / "replies.jsonl"
CLOSE = DATA / "closes.jsonl"
OUT = DATA / "reply-quality.jsonl"

EVID = re.compile(r"(python3|curl|bash|git|grep|ls |df |journalctl|systemctl|cat |sha256|L\d+|§\d|:\d{2,4}|\d+(\.\d+)?%|\d+\s?(GB|MB|ms|s|条|行|席|档|次|G|GiB))")
CONCL = re.compile(r"(结论|裁定|建议|采纳|不采纳|已改|已落格|待你|待总裁|需你|决定|择一|二选一|待总裁裁决|选\s?[ABC])")
JARGON = re.compile(r"[⇒→承：伪影口径落格真源复算落痕]")


def rows(p):
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def norm_doc(d):
    import urllib.parse
    return urllib.parse.unquote(d or "")


def quality(reply, annotation):
    text = (reply.get("text") or "").strip()
    has_evidence = bool(EVID.search(text))
    has_conclusion = bool(CONCL.search(text))
    # 复算落格（2026-10-10 01:17，独立验证环境 dev-verify/president-digest/verify.py 复算发现）：
    # 口语提问无法用词面重合判「是否回答」——复算假红（语义回答无「收益」字样）与假绿
    # （【结论】采纳 + 数字但无解释）各一例。落格判据：口语提问 ⇒ 因果/等价解释标记 + 复算证据。
    has_identifier = bool(re.search(r"[A-Z]{2,}-[A-Z0-9]+|L\d+|§\d|\.md|\.py|\.json", annotation.get("text") or ""))
    keys = re.findall(r"[A-Za-z0-9_\-]{4,}|[\u4e00-\u9fff]{4,}", annotation.get("text") or "")
    overlap = sum(1 for k in keys if k in text)
    if has_identifier:
        linked = overlap >= 1
    else:
        linked = (bool(re.search(r"(收益|价值|因为|所以|意味着|等于|即|答|回答)", text)) and has_evidence) \
            or bool(re.search(r"(选\s?[AB]\b|A/B|A\)|B\)|择一|二选一|A 或 B|A：|B：|同意.{0,80}或.{0,80}拒绝|请签同意|请总裁确认)", text))
    readable = len(text) >= 40 and not (len(JARGON.findall(text)) > 6 and not has_evidence)
    ok = has_evidence and has_conclusion and linked and readable
    return {
        "ok": ok,
        "has_evidence": has_evidence,
        "has_conclusion": has_conclusion,
        "keyword_overlap": overlap,
        "length": len(text),
        "reasons": [r for r in (
            [] if ok else
            ["无复算证据（命令/路径:行号/带单位数字）" if not has_evidence else "",
             "无结论句（结论/裁定/建议/采纳/选A…）" if not has_conclusion else "",
             "未直接回答批注提问" if not linked else "",
             "文本过短或黑话堆砌" if not readable else ""]) if r],
    }


def summarize(text):
    """把黑话答复压成一句结论 + 证据 + 待决。"""
    s = re.sub(r"\s+", " ", text).strip()
    m = CONCL.search(s)
    conclusion = s[max(0, m.start() - 60): m.start() + 120] if m else s[:160]
    ev = EVID.findall(s)
    return {"conclusion": conclusion, "evidence_tokens": ev[:6]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--bounce", action="store_true")
    a = ap.parse_args()

    ann = {x["seq"]: x for x in rows(ANN)}
    raw = [r for r in rows(REP) if r.get("text")]
    # 复算落格（2026-10-10 01:02）：同一 (doc,target) 有多条答复（重写后旧条仍在账本），
    # 判据必须取「最后一条」，否则旧黑话答复永远污染复算结果。
    latest = {}
    for r in raw:
        key = (norm_doc(r.get("doc")), r.get("target") or r.get("seq"))
        ts = str(r.get("ts") or r.get("created_at") or "")
        if key not in latest or ts >= str(latest[key].get("ts") or latest[key].get("created_at") or ""):
            latest[key] = r
    rep = list(latest.values())
    closed = set()
    for c in rows(CLOSE):
        if is_test_row(c):
            continue
        last = c
        key = (norm_doc(last.get("doc")), last.get("target") or last.get("seq"))
        if last.get("status") == "closed":
            closed.add(key)

    report = []
    for r in rep:
        seq = r.get("target") or r.get("seq")
        an = ann.get(seq)
        if not an:
            continue
        q = quality(r, an)
        s = summarize(r.get("text") or "")
        report.append({
            "seq": seq, "doc": norm_doc(r.get("doc")), "author": r.get("author"),
            "severity": an.get("severity"), "quality": q, "summary": s,
            "closed": (norm_doc(r.get("doc")), seq) in closed,
        })

    bad = [x for x in report if not x["quality"]["ok"] and not x["closed"]]
    good = [x for x in report if x["quality"]["ok"] and not x["closed"]]
    closed_bad = [x for x in report if not x["quality"]["ok"] and x["closed"]]

    if a.bounce:
        stamp = datetime.datetime.now().isoformat()
        for x in bad:
            x["action"] = "打回作者席补复算"
            x["bounced_at"] = stamp
        OUT.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in report) + "\n", encoding="utf-8")
        print(json.dumps({"ok": True, "bounced": len(bad), "passed": len(good), "out": str(OUT)}, ensure_ascii=False))
        return 0

    if a.json:
        print(json.dumps({"total": len(report), "pass": len(good), "fail": len(bad),
                          "fail_items": [{"seq": x["seq"], "author": x["author"],
                                         "reasons": x["quality"]["reasons"]} for x in bad]},
                         ensure_ascii=False, indent=2))
        return 0

    print(f"复算答复可闭环性：{len(report)} 条 · 可闭环 {len(good)} · 需打回 {len(bad)}")
    print("\n可闭环（总裁只需签同意/拒绝）：")
    for x in good[:40]:
        print(f"  #{x['seq']} [{x['severity']}] {x['author']} → {x['summary']['conclusion'][:110]}")
    print("\n需打回作者席（不催总裁）：")
    for x in bad:
        print(f"  #{x['seq']} [{x['severity']}] {x['author']} → 缺：{'; '.join(x['quality']['reasons'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
