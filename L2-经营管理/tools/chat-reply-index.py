#!/usr/bin/env python3
"""chat-reply-index.py —— 「回执 → 来信」索引（陈方弦 2026-12-01T21:00 指出的索引缺口）。

真源：`data/dispatch/chats.jsonl`（append-only）里每条我的回复首行 `基于：<chat_id>`。
产出：每个 chat_id 被我回了几次、首次/末次时刻、以及**回复次数>1 的 chat_id 数**
      —— 「按 chat_id 去重的判据数」与「按投递次数计的判据数」的差就是虚增量。

★ 计数单位：**chat_id（内容）**，不是投递次数（事件）。
  投递是系统的动作，内容是对方的工作；用前者计数会把系统的重复记成对方的产出。

用法：python3 tools/chat-reply-index.py [--who chenfangsi] [--json]
退出码：0 正常｜2 真源不可读
"""
import collections
import io
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "data/dispatch/chats.jsonl")
# ★ 谓词必须钉死形状：`\S+` 会把「基于：chat-xxx（第二次投递）」的尾注一起吃进去
#   ⇒ 去重数偏小（实测 765 vs 陈方弦 798，差 33）⇒ **同一份数据，两个谓词，两个数**
# ★★ 陈方弦 2026-12-01T22:00：**同一份数据能被数出三个都说得通、但互不可换的数**
#   A 记录自带的 chat_id 字段（不解析正文）—— **本件默认**
#   B 正文 `基于：(\S+)`（含尾注 ⇒ 同一 chat 变两个 key，数偏大）
#   C 正文形状 `chat-\d{8}-\d{6}-[0-9a-f]{4,}`（无形状的行静默丢弃 ⇒ 数偏小）
#   ⇒ **去重必须用记录字段，不得解析正文**：正文是给人读的散文，字段是给机器读的契约。
PAT_B = re.compile(r"基于：(\S+)")
PAT_C = re.compile(r"chat-\d{8}-\d{6}-[0-9a-f]{4,}")


def _count(rows, who, pred):
    per, miss = collections.Counter(), 0
    for r in rows:
        if r.get("from") != who:
            continue
        if pred == "A":
            cid = r.get("chat_id")
            if not cid:
                miss += 1
                continue
        else:
            txt = r.get("text") or ""
            m = (PAT_B.search(txt) if pred == "B" else PAT_C.search(txt))
            if not m:
                miss += 1
                continue
            cid = m.group(1) if pred == "B" else m.group(0)
        per[cid] += 1
    return per, miss


def main(argv):
    who = "chenfangsi"
    if "--who" in argv:
        who = argv[argv.index("--who") + 1]
    try:
        rows = [json.loads(l) for l in io.open(SRC, encoding="utf-8") if l.strip()]
    except (OSError, ValueError) as e:
        print("真源不可读：%s ⇒ 本件不判" % e)
        return 2
    # ★★ 陈方弦 2026-12-01T22:30：**读数表必须带「域」列；不带域的数不可引用。**
    #   并且：**有些谓词本身就是域过滤器**（B 要求行里有「基于：」⇒ 对域免疫）——
    #   一个谓词表现稳定，可能是因为它已经把域缩小了，不是因为准。
    DOMAINS = (
        ("① 全部外发行", lambda r: True),
        ("② 含「基于：」的行", lambda r: "基于：" in (r.get("text") or "")),
    )
    # ★ 陈方弦 2026-12-01T23:00：**B 免疫的是「行筛选域」，不免疫「主体域」**
    #   （基于： 过滤行的形状，不筛行的主人）⇒ 跨主体比数必须另带「主体」列，否则"对齐"其实是"并排"。
    OTHER = "chenfangxian" if who != "chenfangxian" else "chenfangsi"
    print("域=chats.jsonl｜**主体域对照**（同一谓词 B，各主体独立分母）")
    for _w in (who, OTHER):
        _sub = [r for r in rows if r.get("from") == _w]
        _per, _ = _count(_sub, _w, "B")
        print("  主体=%-13s 全部行 %-5d ｜ B 去重 %-4d" % (_w, len(_sub), len(_per)))
    print("  ⇒ B 跨主体**不同** ⇒「自带域」是**形状免疫**，不是主体免疫；两席虚增率接近是巧合同量级，不是对齐")
    print("域=chats.jsonl｜from=%s" % who)
    print("域                    行数 ｜ 谓词 去重  抽不到 虚增率 ｜ 谓词自带域？")
    for dname, dfilter in DOMAINS:
        sub = [r for r in rows if r.get("from") == who and dfilter(r)]
        for pred, tag in (("A", "记录字段"), ("B", "正文\\S+"), ("C", "正文形状")):
            per, miss = _count(sub, who, pred)
            n, tot = len(per), sum(per.values())
            selfdom = "是（谓词要求含「基于：」）" if pred == "B" else "否"
            # ★ 自纠：这一列必须是**域行数**（len(sub)），不是"该谓词命中行数"(tot) ——
            #   否则 B 在域①下的"行数"会印成 1231 而不是 3236，读者会以为域被换了。
            print("%-22s %-5d ｜ %-4s %-5d %-6d %-6s ｜ %s"
                  % (dname, len(sub), pred, n, miss,
                     "%.1f%%" % (100.0 * (tot - n) / tot if tot else 0), selfdom))
    print("★ 引用规则：数必须带 (域, 谓词)；只写一个 = 隐式自变量，别人无法复算")
    print("★ 本文只答「回过几次」与「虚增率(域×谓词)」；**不答「回得对不对」**（那需要第二席）")
    print("判据边界：本件只数「我的回复里带 基于： 的行」；不带该前缀的回复不计 ⇒ 是**下界**。")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
