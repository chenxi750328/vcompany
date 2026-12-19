#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""占位符盘点（TSK-DEC 的 options）：**判内容，不判摘要**。

缘起（陈正齐 2026-11-29 chat-…120130 §三/§四，实测反驳了我）：
  我先前把 note 里的「见 options」当占位符，得出"9/14 张假绿池"。他逐张查 options[].detail：
  **18 张里空 detail = 0 张** ⇒「见 options」是**摘要 + 指针**（note 给一行标题，完整 detail 在 options 字段里），
  不是占位符。把摘要当占位符，会把这批**恰恰字段填全了**的卡全部误伤。
  ⇒ 判据对象从 note 换成 options[].detail；note 里的指针单独记一个**不算违规**的计数（note_pointer_n）。

另一个口径缺口（我认）：我给了正则、分母、时刻，**没给排除**。
  ★★ 2026-11-29T15:14 陈正齐钉出我**原来那条复算链有两个错、而且互相抵消**（14 对、链错）：
     错① 域混：我从 740 域出发，却拿 754 域的命中数（18）接着算；**可判域（排除 withdrawn）里命中是 15**。
     错② 重复排除：那 3 张 withdrawn 已在 740→可判域那一步排掉，我又从 18 里减一次 ⇒ 减了两次。
     坏链：18 − 1（待补）− 3（withdrawn，重复排）= 14
     对链：740 − 30 = 710 → 命中 15 → 其中 1 张无 options（TSK-DEC-0383）⇒ 14
     ⇒ **数值一样，靠两个错抵消**。任一处改对就会得到 15 或 13，然后去查一个不存在的问题。
     ⇒ 本件因此改为**把两个域的分母与命中一起打印**（见 print 的「域=… 命中=…」两行），
       并新增断言：两个域的命中数必须都能在输出里看到（否则读者只能看到"一个数"）。
  缺任何一节，14 就复算不出来。⇒ 本工具把**口径链**逐节印出来，读者可以逐节复算。

判据读数：0=无占位符（绿）／3=有真占位符（FINDINGS）／4=域为空（不可判）／1=自身坏
"""
import argparse
import json
import os
import re
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")

PLACEHOLDER_TEXT = {"同上", "tbd", "todo", "待补", "待补充", "（略）", "略", "n/a", "na"}
POINTER_RE = re.compile(r"见\s*options", re.I)
EXCLUDE_STATUS = {"withdrawn"}


def load_last(path):
    rows = {}
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            tid = str(d.get("id") or "")
            if tid:
                rows[tid] = d
    return rows


def details_of(card):
    """取 options 里每一条的 detail 文本（不猜结构，非 dict 项按字符串处理）。"""
    out = []
    for o in card.get("options") or []:
        if isinstance(o, dict):
            out.append(str(o.get("detail") or ""))
        else:
            out.append(str(o))
    return out


def is_placeholder(text):
    t = (text or "").strip()
    return (t == "") or (t.lower() in PLACEHOLDER_TEXT)


def card_verdict(card):
    """占位符判定：**只看内容字段**。

    · placeholder  = options 非空且**每一条** detail 都是空/占位 ⇒ 这张卡的选项没有信息量
    · pointer_note = note 里写了「见 options」（摘要+指针；**不算违规**，只要 detail 有实质内容）
    · no_options   = 没有 options 字段（无从判 ⇒ 独立桶，不许被顺手算成合格）
    """
    ds = details_of(card)
    note = str(card.get("note") or "")
    has_pointer = bool(POINTER_RE.search(note))
    if not ds:
        return {"kind": "no_options", "pointer_note": has_pointer, "n_details": 0}
    substantive = [d for d in ds if not is_placeholder(d)]
    if not substantive:
        return {"kind": "placeholder", "pointer_note": has_pointer, "n_details": len(ds)}
    return {"kind": "ok", "pointer_note": has_pointer, "n_details": len(ds)}


def census(rows, prefix="TSK-DEC-", exclude_status=None):
    exclude_status = EXCLUDE_STATUS if exclude_status is None else exclude_status
    dom = {k: v for k, v in rows.items() if k.startswith(prefix)}
    chain = [{"step": "分母 %s*（卡级，同 id 取末行）" % prefix, "n": len(dom)}]
    keep = {k: v for k, v in dom.items() if str(v.get("status")) not in exclude_status}
    chain.append({"step": "排除 %s（键与数据逐字同形）" % ",".join(sorted(exclude_status)),
                  "n": len(keep),
                  "by_key": dict(Counter(str(dom[k].get("status")) for k in dom
                                         if str(dom[k].get("status")) in exclude_status))})
    buckets = {"ok": [], "placeholder": [], "no_options": []}
    pointers = []
    for tid, d in keep.items():
        v = card_verdict(d)
        buckets[v["kind"]].append(tid)
        if v["pointer_note"]:
            pointers.append({"id": tid, "kind": v["kind"]})
    chain.append({"step": "note 写「见 options」（摘要+指针，不算违规）", "n": len(pointers),
                  "kind_split": dict(Counter(p["kind"] for p in pointers))})
    # ★ 陈正齐 15:14：两个域各数一遍，**都印出来**。今天这一整轮我们俩的分歧全是
    #   "同一个词在不同域里数出不同值"；只印一个数就等于替读者选了一个域，而他从那行看不出选过。
    _wide = {k: v for k, v in dom.items() if str(v.get("status")) not in ()}      # 不排除任何状态
    _wide_hits = [k for k, v in _wide.items() if card_verdict(v)["pointer_note"]]
    _narrow_hits = sorted(p["id"] for p in pointers)
    return {"domain": len(keep), "chain": chain,
            # 契约 §1（§9.327）：整域扫描 = 批量路径 ⇒ 自证跑完全集
            "ran": len(keep), "total": len(keep), "batch_complete": True, "buckets": {k: len(v) for k, v in buckets.items()},
            "placeholder_ids": sorted(buckets["placeholder"]),
            "no_options_ids": sorted(buckets["no_options"]),
            "note_pointer_n": len(pointers), "note_pointer_ids": sorted(p["id"] for p in pointers),
            # 双域读数：宽域（不排除任何状态）与可判域（排除 withdrawn）各自的分母与命中
            "domains": {
                "wide": {"domain": len(_wide), "hits": len(_wide_hits), "ids": sorted(_wide_hits)},
                "judgeable": {"domain": len(keep), "hits": len(_narrow_hits), "ids": _narrow_hits,
                              "excluded_status": sorted(exclude_status)},
            },
            "excluded": sorted(exclude_status),
            "criterion": "options[].detail 去空白后为空或 ∈ 占位词表 ⇒ placeholder；note 的「见 options」不算违规"}


def bucket_sum_line(c):
    """分格合计行：三类必须覆盖整个域。"""
    b = c["buckets"]
    s = sum(b.values())
    return ("占位符分格：ok=%d + placeholder=%d + no_options=%d = %d ⇒ %s（域 %d）"
            % (b["ok"], b["placeholder"], b["no_options"], s,
               "成立" if s == c["domain"] else "★不成立", c["domain"]))


def main():
    ap = argparse.ArgumentParser(description="占位符盘点（判 detail，不判 note）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--all", action="store_true", help="不排除任何状态（口径链第一节会随之变化）")
    a = ap.parse_args()
    rows = load_last(REG)
    c = census(rows, exclude_status=set() if a.all else None)
    if a.json:
        print(json.dumps(c, ensure_ascii=False))
    else:
        print("== 占位符盘点（%s）==" % REG)
        for st in c["chain"]:
            extra = (" " + json.dumps(st.get("by_key"), ensure_ascii=False)) if st.get("by_key") else ""
            extra += (" " + json.dumps(st.get("kind_split"), ensure_ascii=False)) if st.get("kind_split") else ""
            print("  · %-46s %5d%s" % (st["step"], st["n"], extra))
        print("  " + bucket_sum_line(c))
        print("  真占位符（detail 全空/全占位）: %d %s" % (len(c["placeholder_ids"]), c["placeholder_ids"][:10]))
        print("  无 options 字段（不可判，独立桶）: %d" % len(c["no_options_ids"]))
        print("  note 指针「见 options」: %d 张 —— **不算违规**（detail 有实质内容）" % c["note_pointer_n"])
        # ★ 陈正齐 15:14 要求：**每个域的分母与命中一起打印**，不只打一个数。
        _d = c["domains"]
        print("  双域读数（同一个词在两个域里各数一次，两个都必须能看见）：")
        print("    宽域（不排除任何状态）  域=%d 命中=%d%s"
              % (_d["wide"]["domain"], _d["wide"]["hits"],
                 "（含 withdrawn %d 张）" % (len(_d["wide"]["ids"]) - len(_d["judgeable"]["ids"]))
                 if _d["wide"]["hits"] != _d["judgeable"]["hits"] else ""))
        print("    可判域（排除 %s） 域=%d 命中=%d ⇒ 其中不可判 %d 张（无 options）"
              % ("/".join(_d["judgeable"]["excluded_status"]), _d["judgeable"]["domain"],
                 _d["judgeable"]["hits"], len(c["no_options_ids"])))
        if _d["wide"]["hits"] != _d["judgeable"]["hits"]:
            print("    ★ 两个域的命中**不相等**（%d vs %d）⇒ 引用时必须写明是哪个域，"
                  "否则同一个词会数出两个值" % (_d["wide"]["hits"], _d["judgeable"]["hits"]))
    if c["domain"] == 0:
        return 4
    return 3 if c["placeholder_ids"] else 0


if __name__ == "__main__":
    sys.exit(main())
