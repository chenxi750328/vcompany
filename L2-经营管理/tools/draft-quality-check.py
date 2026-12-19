#!/usr/bin/env python3
# tools/draft-quality-check.py — 用 dev-verify 判据复算 32 条拟答复草稿的质量
#
# 判据真源：dev-verify/president-digest/verify.py（总裁反馈「答复乱七八遭看不懂」⇒ 落格判据）
# 判据本身已在验证环境复算 6 例全对；本件把同一判据跑在真实草稿上。
# 口径：只读 docs/cog/replies/*.md 与 reports/decision-sheet.json，不写真源、不闭环。
#
# 用法: python3 tools/draft-quality-check.py
import json, re, sys

sys.path.insert(0, "/home/cx/dptest/dev-verify/president-digest")
from verify import quality  # 同源判据，不复制 ⇒ 避免两套口径

SHEET = "/home/cx/dptest/reports/decision-sheet.json"
OUT = "/home/cx/dptest/reports/draft-quality.json"

def main():
    sheet = json.load(open(SHEET, encoding="utf-8"))
    rows = []
    for r in sheet["rows"]:
        text = r.get("block_excerpt") or r.get("judgement_excerpt") or ""
        ann = r.get("annotation_text") or r.get("text") or ""
        ev, con, linked, readable, ok = quality(text, ann)
        rows.append({"seq": r["seq"], "wo": r["wo"], "draft": r["draft_file"],
                     "evidence": ev, "conclusion": con, "answers_question": linked,
                     "readable": readable, "ok": ok,
                     "excerpt_len": len(text),
                     "judgement_only_ok": all(quality(r.get("judgement_excerpt") or "", ann)[:5])})
    bad = [r for r in rows if not r["ok"]]
    out = {"generated": sheet["generated"], "判据真源": "dev-verify/president-digest/verify.py",
           "total": len(rows), "ok": len(rows) - len(bad), "fail": len(bad),
           "fail_detail": bad, "rows": rows}
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"草稿质量复算：{len(rows)} 条，判据通过 {len(rows)-len(bad)}，不通过 {len(bad)}")
    for r in bad[:10]:
        print(f"  seq {r['seq']} ({r['wo']}): 证据{r['evidence']} 结论{r['conclusion']} 回答{r['answers_question']} 可读{r['readable']} 抽取长度{r['excerpt_len']}")

if __name__ == "__main__":
    main()
