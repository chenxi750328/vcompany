#!/usr/bin/env python3
"""0343 dual-run 六段 X/N 双侧统计（同一口径、同一引擎、同一份数据源）

口径（关键——避免两边各报一个数）：
  - 台面卡全集 N_ALL   = 页面上渲染出来的全部待办卡
  - 裁决卡 N_RULING    = 走 ruling-card 十段组件的卡（唯一要求「六段齐全」的一类）
  - 六段 = 【问题】【背景】【描述】【根因】【措施】【决策建议】，且每段必须有正文
用法: dual-six-count.py <DSH文本> <8300文本>
"""
import json
import re
import sys
from pathlib import Path

SEC6 = ["【问题】", "【背景】", "【描述】", "【根因】", "【措施】", "【决策建议】"]

CARDS = [
    ("TSK-DEC-0337", "裁决"),
    ("WO-DIRECTIVE-20261008-174400", "批示"),
    ("RUL-SUMMARY-ANNOTATIONS", "批注汇总"),
    ("closure-stats", "门禁"),
    ("qa-baseline-run", "门禁"),
    ("WO-open", "工单"),
]

_RE_SEC = re.compile(r"^【([^】]{1,20})】(.*)$")

HEADER = re.compile(
    r"^(待裁决·事务|待落实批示|待你拍板|门禁 FAIL|待验收 WO)\s*(?:·|\t)\s*(.+?)(?:\s*\[[^\]]*\])?\s*$"
)


def card_type(cid):
    for k, v in CARDS:
        if cid == k or cid.startswith(k) or k.startswith(cid):
            return v
    return "未知"


def card_spans(text):
    marks, upto = [], 0
    for ln in text.splitlines(keepends=True):
        raw = ln.rstrip("\n")
        m = HEADER.match(raw)
        if m:
            cid = re.split(r"\s*\[", m.group(2))[0].strip()
            marks.append((cid, upto))
        upto += len(ln)
    return marks, len(text)


def sections_of(seg):
    found, cur, buf = {}, None, []
    for line in seg.splitlines():
        t = line.strip()
        m = _RE_SEC.match(t)
        if m:
            if cur is not None:
                found[cur] = "\n".join(buf).strip()
            cur, buf = m.group(1), ([m.group(2).strip()] if m.group(2).strip() else [])
        elif cur is not None:
            buf.append(t)
    if cur is not None:
        found[cur] = "\n".join(buf).strip()
    return found


def measure(text):
    marks, total = card_spans(text)
    rows = []
    for idx, (cid, start) in enumerate(marks):
        end = marks[idx + 1][1] if idx + 1 < len(marks) else total
        secs = sections_of(text[start:end])
        hit = [s for s in SEC6 if secs.get(s.strip("【】"), "").strip()]
        rows.append({"卡": cid, "类": card_type(cid),
                     "六段命中": f"{len(hit)}/6", "齐全": len(hit) == 6})
    return rows


def dedupe(rows):
    """同一张卡可能被渲染两次（DSH 的「⚠ 填写不合规」块会把卡头再列一遍）。
    同 id 取命中段最多的那次，避免同一张卡被算成两张。"""
    best = {}
    for r in rows:
        k = r["卡"]
        if k not in best or r["六段命中"] > best[k]["六段命中"]:
            best[k] = r
    order = [r["卡"] for r in rows]
    seen, out = set(), []
    for k in order:
        if k not in seen:
            seen.add(k)
            out.append(best[k])
    return out


def roll(rows):
    n = len(rows)
    ok = sum(1 for r in rows if r["齐全"])
    rul = [r for r in rows if r["类"] == "裁决"]
    return n, ok, len(rul), sum(1 for r in rul if r["齐全"])


def main():
    import _cli
    _cli.parse_args(prog="tools/dual-six-count.py",
                    description="0343 dual-run 六段 X/N 双侧统计（同一口径、同一引擎、同一份数据源）")
    dsh = Path(sys.argv[1]).read_text(encoding="utf-8", errors="ignore")
    site = Path(sys.argv[2]).read_text(encoding="utf-8", errors="ignore")
    A, B = dedupe(measure(dsh)), dedupe(measure(site))
    na, oka, ra, roka = roll(A)
    nb, okb, rb, rokb = roll(B)
    same = na == nb and all(a["六段命中"] == b["六段命中"] and a["卡"] == b["卡"]
                            for a, b in zip(A, B))
    out = {
        "口径": {
            "台面卡全集N": "页面上渲染的全部待办卡",
            "裁决卡N": "走 ruling-card 十段组件的卡（唯一要求六段齐全的一类）",
            "六段": SEC6,
            "判据": "段标题存在 且 该段正文非空",
        },
        "DSH_3081": {"台面卡": f"{oka}/{na}", "裁决卡": f"{roka}/{ra}", "逐卡": A},
        "8300_todo": {"台面卡": f"{okb}/{nb}", "裁决卡": f"{rokb}/{rb}", "逐卡": B},
        "双侧逐卡一致": same,
        "非裁决卡差异": [
            {"卡": a["卡"], "类": a["类"], "DSH": a["六段命中"], "8300": b["六段命中"]}
            for a, b in zip(A, B)
            if a["类"] != "裁决" and a["六段命中"] != b["六段命中"]
        ],
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if same else 2


if __name__ == "__main__":
    sys.exit(main())
