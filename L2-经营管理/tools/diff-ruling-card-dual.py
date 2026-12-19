#!/usr/bin/env python3
"""0343 dual-run 逐字段一致比对：DSH 3081 面板 vs 8300 todo.html

口径：
  1) 裁决卡口径 = 页面上带 ruling-card 十段的卡（本例 TSK-DEC-0337）
  2) 逐字段 = 十段标题 + 每段正文，规范化（去首尾空白、折叠连续空白）后逐字比对
  3) 六段口径 = 【问题】【背景】【描述】【根因】【措施】【决策建议】
"""
import json
import re
import sys
from pathlib import Path

SEC10 = ["【问题】", "【背景】", "【要您裁】", "【描述】", "【根因】",
         "【措施】", "【不裁会怎样】", "【选项】", "【决策建议】", "【证据】"]
SEC6 = ["【问题】", "【背景】", "【描述】", "【根因】", "【措施】", "【决策建议】"]

_RE_SEC = re.compile(r"^【([^】]{1,20})】(.*)$")


def parse(text):
    """切段 -> {段名(不带括号): 正文}"""
    parts, cur, buf = {}, None, []
    for line in text.splitlines():
        t = line.strip()
        m = _RE_SEC.match(t)
        if m:
            if cur is not None:
                parts[cur] = "\n".join(buf).strip()
            cur, buf = m.group(1), ([m.group(2).strip()] if m.group(2).strip() else [])
        elif cur is not None:
            buf.append(t)
    if cur is not None:
        parts[cur] = "\n".join(buf).strip()
    return parts


def norm(s):
    return re.sub(r"\s+", "", str(s or ""))


# 末段（【证据】）之后紧跟的是「处置控件区」，两页控件外观本就不同（DSH 带选项全文、
# 8300 只给 A/B 标签）。比对字段内容时必须剥掉，否则会把控件差异误报成字段不一致。
_CTRL = re.compile(
    r"^(裁决（点选即签）[:：]?|裁决[:：]|或驳回[:：]?|驳回|原文\s*↗|⚠|列出 open 工单|复跑门禁|不需总裁处理"
    # DSH 把「状态\t等级」徽标渲染在卡尾（表格单元格），不属于字段正文
    r"|待总裁裁\t|待你拍板\t|待指派\t|FAIL\t|open\t|pending_president\t)"
)


def strip_controls(body):
    """剥掉段正文尾部的处置控件/下卡分隔行，只留内容。"""
    kept = []
    for ln in str(body or "").splitlines():
        if _CTRL.match(ln.strip()):
            break
        kept.append(ln)
    return "\n".join(kept).strip()


def card_block(text, card_id):
    """取某张卡的渲染块：从卡标题行到下一个卡标题/结尾"""
    lines = text.splitlines()
    start = None
    for i, ln in enumerate(lines):
        if card_id in ln:
            start = i
            break
    if start is None:
        return ""
    # 向后找到下一个「类型 · 编号」形态的卡头或明显的分隔
    out = []
    for ln in lines[start:]:
        out.append(ln)
        if len(out) > 1 and re.search(r"^(待裁决|待落实批示|待你拍板|门禁 FAIL|待验收 WO)\s*·", ln.strip()):
            out.pop()
            break
    return "\n".join(out)


def main():
    import _cli
    _cli.parse_args(prog="tools/diff-ruling-card-dual.py",
                    description="0343 dual-run 逐字段一致比对：DSH 3081 面板 vs 8300 todo.html")
    dsh_txt = Path(sys.argv[1]).read_text(encoding="utf-8", errors="ignore")
    site_txt = Path(sys.argv[2]).read_text(encoding="utf-8", errors="ignore")
    card = sys.argv[3] if len(sys.argv) > 3 else "TSK-DEC-0337"

    a = parse(card_block(dsh_txt, card))
    b = parse(card_block(site_txt, card))

    # 只保留十段里的段，避免把页面其它文本算进来
    def ten(p):
        return {k: p[k] for k in [s.strip("【】") for s in SEC10] if k in p}

    A, B = ten(a), ten(b)

    rows = []
    for s in SEC10:
        k = s.strip("【】")
        va, vb = strip_controls(A.get(k)), strip_controls(B.get(k))
        same = (va is not None and vb is not None and norm(va) == norm(vb))
        rows.append({
            "字段": s,
            "DSH": "有" if va is not None else "缺",
            "8300": "有" if vb is not None else "缺",
            "逐字一致": "✅" if same else ("—" if va is None or vb is None else "❌"),
            "DSH正文长度": len(norm(va)) if va else 0,
            "8300正文长度": len(norm(vb)) if vb else 0,
            "DSH正文": va if len(norm(va)) <= 200 else norm(va)[:200] + "…",
            "8300正文": vb if len(norm(vb)) <= 200 else norm(vb)[:200] + "…",
        })

    six_a = [s for s in SEC6 if A.get(s.strip("【】"))]
    six_b = [s for s in SEC6 if B.get(s.strip("【】"))]
    ten_a = [s for s in SEC10 if A.get(s.strip("【】"))]
    ten_b = [s for s in SEC10 if B.get(s.strip("【】"))]
    all_same = all(r["逐字一致"] in ("✅",) for r in rows)

    res = {
        "卡": card,
        "六段_DSH": f"{len(six_a)}/6",
        "六段_8300": f"{len(six_b)}/6",
        "十段_DSH": f"{len(ten_a)}/10",
        "十段_8300": f"{len(ten_b)}/10",
        "十段全字段逐字一致": all_same,
        "字段": rows,
    }
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if all_same else 2


if __name__ == "__main__":
    sys.exit(main())
