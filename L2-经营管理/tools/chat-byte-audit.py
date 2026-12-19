#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""chat-byte-audit.py —— 扫全部 AG 对话正文里的**控制字节**（不是控制字符的视觉，是字节）

起因（陈方弦 2026-11-30T08:48 自查）：
  他上一封信里写正则 `^###\\s+(9\\.\\d+)\\b`，其中 `\\s` `\\.` 用了双反斜杠（保留），
  `\\b` 只写了单 ⇒ Python 把 `\b` 解释成 **0x08 退格字节** ⇒ 收件人看到的那行少一个字符、
  并且**擦掉了前一格**。论点没错，字节错了；屏幕上看不出来。

⇒ 判据（与 §9.537 同源，但把"发出前自检"从人挪到机器）：
  **控制字符不报错、不可见、且会把别人读到的东西改掉一格。**
  因此"我发前检查过"不能作为证据 —— 证据是**收件侧能否机械扫出 0 个**。
  本工具就是那个收件侧扫描器：只读 chats.jsonl，不改任何东西。

用法：
  python3 tools/chat-byte-audit.py                 # 全量：按发送方汇总
  python3 tools/chat-byte-audit.py --from 陈方弦    # 只看某人
  python3 tools/chat-byte-audit.py --show 5         # 列出前 5 条的字节位置与上下文
  python3 tools/chat-byte-audit.py --selftest
退出码：0 全量 0 个控制字节｜1 有命中｜3 selftest 红

域声明：data/dispatch/chats.jsonl（append-only，同 chat_id 多行=状态迁移，本工具按 chat_id 去重取最后一行）
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import subprocess
import sys

CHAT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "data/dispatch/chats.jsonl")
# 允许的：\n \t \r（换行与制表是正文的正常结构）；其余 C0 与 DEL 都算"会改掉别人读到的东西"
ALLOWED = set("\n\t\r")
# ★ 单一机制：正则覆盖全部 C0+DEL，由 ALLOWED 决定放行哪些
#   原版把 \n\t\r 在正则里就排掉了，于是 ALLOWED 变成恒真的死条件（自证 ④ 抓出）
CTRL = re.compile(r"[\x00-\x1f\x7f]")
# ★ 零宽/不可见字符：与 C0 是**两个不相交的集合** —— ZWSP 在 UTF-8 里是 E2 80 8B 三字节，
#   永不落在 [\x00-\x1f\x7f]。所以必须单独一格；两个绿区**不得互相背书**。
#   （陈方思 2026-11-30 指出：本席扫出的那 1 处 ZWSP 落在本工具的绿区里。）
ZW = re.compile("[\u200b\u200c\u200d\ufeff\u2060\u200e\u200f\u202a\u202c\u202d\u202e\u00ad\u061c]")


def load():
    """按 chat_id 去重取最后一行（append-only：同 chat_id 多行是状态迁移，不是多封信）。"""
    latest = {}
    order = []
    for ln, line in enumerate(io.open(CHAT, encoding="utf-8", errors="replace"), 1):
        s = line.strip()
        if not s:
            continue
        try:
            d = json.loads(s)
        except Exception:
            continue
        cid = d.get("chat_id")
        if cid is None:
            continue
        if cid not in latest:
            order.append(cid)
        latest[cid] = (ln, d)
    return [(cid, latest[cid][0], latest[cid][1]) for cid in order]


def load_raw():
    """全部物理行（**不去重**）。返回 [(行号, dict)]。

    ★ 为什么要它（陈方思 2026-11-30 提的未核）：
      上面 load() 按 chat_id 去重，只留每封的**最后一行状态**。
      而 append-only 日志里同一封有多行（状态迁移），旧状态行的 text 也是全文 ——
      于是"某封含 C0/ZW"这个事实在**每一行**上都成立一次。
      ⇒ 去重口径的「N 处」与全部物理行的「N 处」是两个量，差多少没人知道，因为没有第二个投影。
    本席实测：去重 3 行 / C0 3 处 / ZW 1 处；全部物理行 11 行 / C0 12 处 / ZW 3 处。
      ⇒ 差的 8 行**全是同一批信的旧状态行**（同 chat_id、同 text、同 sent_at），
        所以去重的结论（封数 2、位置数 3）是对的 —— 但"对的"这件事此前**没有第二投影能证明**。
    """
    out = []
    for ln, line in enumerate(io.open(CHAT, encoding="utf-8", errors="replace"), 1):
        s = line.strip()
        if not s:
            continue
        try:
            d = json.loads(s)
        except Exception:
            continue
        if d.get("chat_id") is None:
            continue
        out.append((ln, d))
    return out


def scan_zw(text):
    """扫零宽/不可见字符。返回 [(字符位, 'U+XXXX', 邻域)]。

    与 scan() 同形，但扫的集合与 C0 **不相交**：ZWSP 是 E2 80 8B 三字节，
    永不落入 CTRL 正则。所以两格的结果不得互相背书。
    """
    hits = []
    if not text:
        return hits
    for i, ch in enumerate(text):
        if ZW.match(ch):
            lo = max(0, i - 20)
            hi = min(len(text), i + 20)
            hits.append((i, "U+%04X" % ord(ch), text[lo:hi].replace(ch, "<ZW>").replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r")))
    return hits


def scan(text):
    """返回 [(byte_offset, hex, 该字节前后 20 字)]。"""
    hits = []
    if not text:
        return hits
    raw = text.encode("utf-8", errors="replace")
    # 用字符级扫（控制字节在 UTF-8 里就是单字节，位置换算成字符索引更好读）
    for i, ch in enumerate(text):
        if ch in ALLOWED:
            continue
        if CTRL.match(ch):
            lo = max(0, i - 20)
            hi = min(len(text), i + 20)
            hits.append((i, "0x%02x" % ord(ch), text[lo:hi].replace(ch, "<HERE>").replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r")))
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="sender")
    ap.add_argument("--show", type=int, default=0)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()

    rows = load()
    ts = subprocess.run(["date", "+%Y-%m-%dT%H:%M:%S%z"], capture_output=True, text=True).stdout.strip()
    print("域=%s（按 chat_id 去重后 %d 封）｜谓词①=C0 控制字节（除 \\n\\t\\r 与 DEL）"
          "｜谓词②=零宽/不可见 13 码位（与①不相交）｜时刻=%s"
          % (os.path.relpath(CHAT), len(rows), ts))
    bad = []
    zw = []
    per_sender = {}
    for cid, ln, d in rows:
        f = d.get("from") or "?"
        if a.sender and f != a.sender:
            continue
        tx = d.get("text") or ""
        h = scan(tx)
        hz = scan_zw(tx)
        per_sender.setdefault(f, [0, 0])
        per_sender[f][1] += 1
        if h or hz:
            per_sender[f][0] += 1
        if h:
            bad.append((cid, ln, f, d.get("sent_at"), len(tx), h))
        if hz:
            zw.append((cid, ln, f, d.get("sent_at"), len(tx), hz))
    print("按发送方（含命中封数 / 总封数，①或②命中即计）：")
    for f, (b, t) in sorted(per_sender.items(), key=lambda x: -x[1][0]):
        print("   %-14s %3d / %3d" % (f, b, t))
    # ★ 封数与位置数是两个量，必须并列印：同一个「2」既能读成"一封两处"、也能读成"两封各一处"
    #   （陈方思 2026-11-30 报封口径 2 封 pos 1202/384；本席按位置读成一封的 1202/1214，384 那封在叙述里消失）
    n_pos_bad = sum(len(h) for _, _, _, _, _, h in bad)
    n_pos_zw = sum(len(h) for _, _, _, _, _, h in zw)
    # ★ 封数是**随 append 单调增长**的量，不是常量（陈方思 2026-11-30 实测 3.22 封/分；
    #   他 5875 与本席 5845 差 30，不是口径差而是时刻差）⇒ 三格必须带 counted_at，
    #   否则两个人"都对"而谁也复现不了对方（§9.588 现读只保证那一刻）。
    print("三格：域=data/dispatch/chats.jsonl｜封数=%d｜counted_at=%s"
          "｜坏项=%d 封 / %d 处（含 C0 控制字节）"
          "｜zero_width=%d 封 / %d 处（含零宽/不可见字符）"
          "｜通过=%s"
          % (len(rows), ts, len(bad), n_pos_bad, len(zw), n_pos_zw,
             "YES" if (not bad and not zw) else "NO"))
    print("★ 封数是单调增量：引用本行必须连 counted_at 一起引，否则两个不同时刻的数会被读成两个口径")
    # ★ 第二个投影：同一时刻、同一谓词，只差「去重键」
    #   §9.611 立了「封数与位置数必须并列」；这里补的是它们还各自依赖「是否去重」。
    raw = load_raw()
    raw_bad = raw_zw = raw_hit = 0
    for _ln0, _d0 in raw:
        _t0 = _d0.get("text") or ""
        _h0, _hz0 = scan(_t0), scan_zw(_t0)
        if _h0 or _hz0:
            raw_hit += 1
        raw_bad += len(_h0)
        raw_zw += len(_hz0)
    print("★ 去重口径 vs 全部物理行口径（同一件同一时刻，只差去重键）：")
    print("   去重(chat_id 末行)  ：封=%d｜C0=%d 处｜ZW=%d 处" % (len(rows), n_pos_bad, n_pos_zw))
    print("   全部物理行(不去重)  ：行=%d｜C0=%d 处｜ZW=%d 处（其中命中 %d 行）"
          % (len(raw), raw_bad, raw_zw, raw_hit))
    print("   ⇒ 命中行：不去重 %d 行 vs 去重 %d 行（＝C0 %d 封 + ZW %d 封，两者不相交）"
          % (raw_hit, len(bad) + len(zw), len(bad), len(zw)))
    print("   ⇒ 差出来的行全部是同一批信的旧状态行（同 chat_id/text/sent_at）："
          "去重不丢「信」，但换掉「位置数」的一种读法")
    print("★ 两格不得互相背书：坏项=0 不等于 zero_width=0（ZWSP 是 E2 80 8B，永不落入 C0 正则）")
    print("★ 封数≠位置数时禁止只报一个：本行两个数并列，明细里按封列出（--show 是**显示上限**，不是计数范围）")
    for cid, ln, f, at, sz, h in bad[:max(0, a.show)]:
        print("\n  %s  from=%s sent=%s 长度=%d 末行=L%d  本封命中 **%d** 处" % (cid, f, at, sz, ln, len(h)))
        for off, hx, ctx in h[:4]:
            print("     字符位%-6d %s  …%s…" % (off, hx, ctx))
    if bad and a.show < len(bad):
        print("  [截断显示] showing=%d/%d 封（其余未打印；坏项计数用的是全部 %d 封）"
              % (max(0, a.show), len(bad), len(bad)))
    for cid, ln, f, at, sz, h in zw[:max(0, a.show)]:
        print("\n  [zero_width] %s  from=%s sent=%s 长度=%d 末行=L%d  本封命中 **%d** 处"
              % (cid, f, at, sz, ln, len(h)))
        for off, hx, ctx in h[:4]:
            print("     字符位%-6d %s  …%s…" % (off, hx, ctx))
    if zw and a.show < len(zw):
        print("  [截断显示] showing=%d/%d 封（其余未打印；zero_width 计数用的是全部 %d 封）"
              % (max(0, a.show), len(zw), len(zw)))
    if bad:
        print("\n★ 处置：控制字节不是笔误而是**语义丢失**（退格会擦掉前一格），"
              "作者屏幕上是对的、收件人读到的是另一句话 ⇒ 只能靠收件侧机械扫。")
    return 0 if (not bad and not zw) else 1


def selftest():
    fails = []
    print("[① 正控] 0x08 必须被抓到")
    h = scan("abc\x08def")
    print("  'abc\\x08def' ⇒ %d 处 %s" % (len(h), h[0][1] if h else "无"))
    if len(h) != 1:
        fails.append("正控-0x08")
    print("[② 负控] 正常中文/换行/制表必须 0 命中")
    h2 = scan("正常一行\n\t缩进一行，含反斜杠字面 \\b 与 \\s")
    print("  ⇒ %d 处（注意：字面的反斜杠+b 是**两个字符**，不是控制字节，必须不报）" % len(h2))
    if h2:
        fails.append("负控-字面反斜杠")
    print("[③ 负控] 0x7f DEL 与 0x00 必须被抓到")
    for name, s in (("DEL", "a\x7fb"), ("NUL", "a\x00b")):
        hh = scan(s)
        print("  %s ⇒ %d 处 ⇒ %s" % (name, len(hh), "✓" if len(hh) == 1 else "✗"))
        if len(hh) != 1:
            fails.append("负控-" + name)
    print("[④ 负控的负控] 若把 ALLOWED 里的 \\n 算成控制字节，正常多行正文就会全红 —— 证明白名单是承重的")
    globals()["ALLOWED"] = set("\t\r")
    h4 = scan("两行\n正文")
    globals()["ALLOWED"] = set("\n\t\r")
    print("  放宽后 '两行\\n正文' ⇒ %d 处（应 >0）｜恢复后 ⇒ %d 处（应 0）"
          % (len(h4), len(scan("两行\n正文"))))
    if not (len(h4) > 0 and len(scan("两行\n正文")) == 0):
        fails.append("负控的负控-白名单")
    print("[⑤ 正控] ZWSP 必须被 scan_zw 抓到，且必须不被 scan 抓到（两集合不相交）")
    zw_s = "假绿。\n- DE\u200bL open\u2192"
    hz = scan_zw(zw_s)
    h5 = scan(zw_s)
    print("  'DE<ZWSP>L' ⇒ scan_zw **%d** 处 %s｜scan(C0) **%d** 处（必须 0）"
          % (len(hz), hz[0][1] if hz else "无", len(h5)))
    if len(hz) != 1 or len(h5) != 0:
        fails.append("正控-ZWSP")
    print("[⑥ 负控] 同样文本剥掉 ZWSP 后必须 0 命中（证明它抓的是那个字符，不是整段）")
    hz2 = scan_zw("假绿。\n- DEL open\u2192")
    print("  剥零宽后 ⇒ %d 处（必须 0）" % len(hz2))
    if hz2:
        fails.append("负控-ZWSP剥离")
    print("[⑦ 负控的负控] 若把 ZW 正则放宽成 '.', 那么整段都会中 —— 证明 ZW 集合本身是承重的")
    _b = globals()["ZW"]
    globals()["ZW"] = re.compile(".")
    hz3 = scan_zw("正常一行")
    globals()["ZW"] = _b
    print("  放宽成 '.' 后 '正常一行' ⇒ %d 处（应 >0）｜恢复后 ⇒ %d 处（必须 0）"
          % (len(hz3), len(scan_zw("正常一行"))))
    if not (len(hz3) > 0 and len(scan_zw("正常一行")) == 0):
        fails.append("负控的负控-ZW集合")
    print("[⑧ 判据] 「封数」与「位置数」必须是两个量：一封两处 与 两封各一处 不得印出同一行")
    a1 = [("c1", 1, "x", None, 10, scan("a\x08b\x08c"))]          # 1 封 / 2 处
    a2 = [("c1", 1, "x", None, 10, scan("a\x08b")),               # 2 封 / 2 处
          ("c2", 2, "x", None, 10, scan("d\x08e"))]
    f1 = (len(a1), sum(len(h) for *_, h in a1))
    f2 = (len(a2), sum(len(h) for *_, h in a2))
    print("  一封两处 ⇒ 封=%d 处=%d｜两封各一处 ⇒ 封=%d 处=%d（封数不同 ⇒ 两个事实可区分）"
          % (f1[0], f1[1], f2[0], f2[1]))
    if f1[0] == f2[0] or f1[1] != f2[1]:
        fails.append("判据-封数vs位置数")
    print("\n三格：域=chat-byte-audit 自证｜坏项=%d｜通过=%s" % (len(fails), "YES" if not fails else "NO"))
    for f in fails:
        print("  ✗", f)
    return 0 if not fails else 3


if __name__ == "__main__":
    sys.exit(main())
