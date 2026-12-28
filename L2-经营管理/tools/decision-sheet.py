#!/usr/bin/env python3
# tools/decision-sheet.py — 总裁裁决一页表（机械抽取，不代答、不自签）
#
# 目的：32 条未闭环批注的「答复草稿 + 复算证据」已落格，但闭环权在总裁（§15）。
# 本件把每条批注压缩成可表决的一行：责任席 / WO / 判定 / 依据要点 / 待确认项 / 内联闭环按钮。
# 抽取来源：docs/cog/replies/*.md（独立答复席落格件） + reports/open-items.json。
# 口径：只抽取「拟答复」与「待总裁确认项」段落原文，不改写、不补写。
#
# 用法: python3 tools/decision-sheet.py
import json, os, re, datetime

# 答复原文在软件仓；台账两份决策表跟 VCOMPANY_LEDGER_ROOT，缺省是脚本算出的检出。
_SW = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_LEDGER = os.environ.get("VCOMPANY_LEDGER_ROOT") or _SW
REPLIES = os.path.join(_SW, "docs/cog/replies")
OPEN = os.path.join(_LEDGER, "reports/open-items.json")
OUT = os.path.join(_LEDGER, "reports/decision-sheet.json")
SITE = os.path.join(_LEDGER, "reviews-site/data/decision-sheet.json")


def extract(text, header_re, stop_re):
    """取 header 之后、下一个同级 header 之前的段落原文。"""
    m = re.search(header_re, text)
    if not m:
        return ""
    rest = text[m.end():]
    nxt = re.search(stop_re, rest)
    return (rest[:nxt.start()] if nxt else rest).strip()


def main():
    import _cli
    args = _cli.parse_args(prog="tools/decision-sheet.py",
                           description="未闭环裁决决策单生成（默认 dry-run，--apply 落盘）",
                           writes=True)
    apply = args.apply
    items = json.load(open(OPEN, encoding="utf-8"))["items"]
    open_items = [i for i in items if not i["closed"]]

    drafts = {}
    for f in sorted(os.listdir(REPLIES)):
        if not f.endswith(".md"):
            continue
        txt = open(os.path.join(REPLIES, f), encoding="utf-8").read()
        drafts[f[:-3]] = txt

    rows = []
    for it in open_items:
        seq = it["seq"]
        file, txt = None, ""
        for name, t in drafts.items():
            if re.search(rf"seq\s+{seq}\b", t) or re.search(rf"#{seq}\b", t):
                file, txt = name, t
                break
        judgement = ""
        basis = ""
        pending = []
        if txt:
            # 段落定位复算教训（2026-10-10 18:4x）：草稿常把多条批注合并成一节
            # （如 "## 6. seq 42 / 43 · ..."），只匹配 "seq N" 会漏 4 条（33/38/40/43）。
            # 复算教训（2026-10-10 18:5x）：草稿末尾的「复算命令清单」也含 "seq N" 标题，
            # 首个匹配会命中附录而非答复节 ⇒ 取「含拟答复」的那节，而非首个匹配。
            # 复算教训（2026-10-10 18:5x）：节边界不能取「下一个标题」，
            # 因为拟答复在 ### 子节里；必须取「下一个同级或更高级标题」。
            # 复算教训（2026-10-10 18:5x）：草稿里的复算证据块常引用被审件的标题
            # （如 ```markdown 内的 "## 4. 功能需求"），若把它当节边界，答复节被截断
            # ⇒ 标题扫描必须跳过围栏代码块。
            blocks = []
            in_fence = False
            heads = []
            pos = 0
            for line in txt.split("\n"):
                if line.strip().startswith("```"):
                    in_fence = not in_fence
                    pos += len(line) + 1
                    continue
                if not in_fence:
                    mm = re.match(r"#{2,4}\s+[^\n]*", line)
                    if mm:
                        heads.append((pos, len(mm.group(0)) - len(mm.group(0).lstrip("#")),
                                     mm.group(0), pos + len(line)))
                pos += len(line) + 1
            for i, (st, lvl, title, end) in enumerate(heads):
                if re.search(rf"seq\s+[^\n]*\b{seq}\b|#{seq}\b", title):
                    nxt = len(txt)
                    for j in range(i + 1, len(heads)):
                        if heads[j][1] <= lvl:
                            nxt = heads[j][0]
                            break
                    blocks.append(txt[end:nxt])
            block = next((b for b in blocks if "拟答复" in b), blocks[0] if blocks else txt)
            jm = re.search(r"拟答复[^\n]*\n(.{0,2000})", block, re.S)
            if jm:
                judgement = re.sub(r"\n> ?", "\n", jm.group(1)).strip()
            pm = re.search(r"待总裁确认项[^\n]*\n(.{0,900})", block, re.S)
            if pm:
                pending = [l.strip("- 0123456789. \n") for l in pm.group(1).splitlines() if l.strip()]
                pending = [l for l in pending if l][:6]
        rows.append({
            "seq": seq,
            "doc": it["doc"],
            "severity": it.get("severity"),
            "owner": it.get("owner_seat") or it.get("owner"),
            "wo": it.get("wo"),
            "gap_type": it.get("gap_type"),
            "annotation_text": it.get("text", ""),
            "draft_file": file,
            "judgement_excerpt": judgement[:2000],
            "block_excerpt": block, "block_len": len(block),
            "pending_confirmations": pending,
            "pending_count": len(pending),
            "close_action": {"endpoint": "/api/closes", "payload": {"doc": it["doc"],
                                                                     "target": seq, "action": "close", "by": "总裁"}},
        })

    by_wo = {}
    for r in rows:
        by_wo.setdefault(r["wo"] or "无 WO", []).append(r["seq"])

    out = {
        "generated": datetime.datetime.now().astimezone().isoformat(),
        "口径": "未闭环 = closes.jsonl 按 target 聚合取最后一行 status!=closed；答复与闭环分离（§15：编排者不代答不代签）",
        "open_total": len(rows),
        "draft_covered": sum(1 for r in rows if r["draft_file"]),
        "pending_confirmations_total": sum(r["pending_count"] for r in rows),
        "by_wo": {k: v for k, v in sorted(by_wo.items())},
        "rows": rows,
    }
    if apply:
        json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        json.dump(out, open(SITE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    else:
        print(f"[dry-run] 未落盘：将写 {OUT} 与 {SITE}（加 --apply 落盘）")
    print(f"未闭环 {len(rows)}｜草稿覆盖 {out['draft_covered']}｜待确认项合计 {out['pending_confirmations_total']}")
    for k, v in sorted(by_wo.items()):
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
