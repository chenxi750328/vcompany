#!/usr/bin/env python3
"""引用锚点解析：把「行号」换成「文本锚点 + blob」（陈方弦 2026-11-29T00:21 §三）。

★ 为什么要有这件：
  我报过 `:388[:160]｜:419/:462[:300]｜:500[:400]｜:412/:457/:496/:520[:4000]｜:473[:1200]`，
  arch 在另一版量到 `:417｜:448/:492｜:533｜:441/:487/:529/:553｜:506` —— **五个长度量全对，五个行号全错（+29/+29/+30/+33/+33）**。
  > 长度是内容，行号是位置；内容留在原地，位置跟着它上面每一行移动。
  ⇒ 判据：引用行号必须同时给 blob；否则"行号对不上"会被读成"谁记错了"，而它其实是"两次读的是不同版"。
★ 本件做法：给**文本锚点**（不会漂），机械解析出**当前行号 + blob + 该行原文**；
  同一锚点出现多处 ⇒ 必须报出来（≥2 时行号没有分辨力，和"引用键出现两次"是同一族）。
用法：
  python3 tools/cite-anchor.py tools/ag-chat.py --find 'reply_head'
  python3 tools/cite-anchor.py tools/ag-chat.py --find '[:300]' --find '[:400]'
  python3 tools/cite-anchor.py tools/ag-chat.py --find 'X' --selftest-check
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import blob_sha, stamp  # noqa: E402


def _where(line, needle):
    """命中在代码里、注释里、还是字符串里。

    ★ 三档，因为处置不同：代码=锚点｜注释=旁白（不许当锚点）｜字符串=提到（更不许）。
    ★ 极简判定（单行）：`#` 之前出现 ⇒ code；之后 ⇒ comment；引号内 ⇒ string。
      复杂形态（三引号跨行）这里只看单行 —— 宁可判成"没看出"，也不假装看穿。
    """
    i = line.find(needle)
    if i < 0:
        return "none"
    j = line.find("#")
    if j >= 0 and i > j:
        return "comment"
    for q in ('"', "'"):
        a, b = line.find(q), line.rfind(q)
        if 0 <= a < i < b:
            return "string"
    return "code"


def find_anchors(path, needles):
    try:
        lines = open(path, encoding="utf-8", errors="ignore").read().split("\n")
    except OSError as e:
        return {"ok": False, "rc": 2, "code": "E_FILE_UNREADABLE", "detail": str(e)[:120]}
    out = []
    for nd in needles:
        hits = [{"line": i + 1, "text": lines[i].rstrip()[:160],
                 "where": _where(lines[i], nd)}
                for i, ln in enumerate(lines) if nd in ln]
        # ★ arch 2026-11-29T01:43 §六：`--find reply_head` 得 count=7，其中 **5 处是注释里的"提到"**
        #   ⇒ 只凭名字/行号都会指错，因为**"提到"与"主张"字面上完全同形**。
        #   ⇒ 把命中的**位置类别**单列出来：代码 / 注释 / 字符串。判据只该拿"代码"那一档当锚点。
        _code = [h for h in hits if h["where"] == "code"]
        _cmt = [h for h in hits if h["where"] == "comment"]
        out.append({"needle": nd, "count": len(hits), "count_code": len(_code),
                    "count_comment": len(_cmt), "count_other": len(hits) - len(_code) - len(_cmt),
                    "hits": hits[:8], "ambiguous": len(hits) > 1,
                    "note": ("锚点唯一：行号可引用（并带上 blob）" if len(_code) == 1 else
                             ("锚点 0 处：文本已变，行号引用失效" if not hits else
                              ("**只有注释在提它（代码里%s）** ⇒ 这不是锚点，是旁白" % ("没有" if not _code else "%d 处" % len(_code)))
                              if not _code else
                              "代码里 %d 处、注释里 %d 处：行号没有分辨力" % (len(_code), len(_cmt))))})
    b = blob_sha(path)
    return {"ok": True, "rc": 0, "file": path, "blob": (b or "")[:8], "blob_full": b,
            "ts": stamp(path).split("｜ts=")[-1], "anchors": out}


def selftest():
    import tempfile
    ok = bad = 0

    def chk(name, cond, detail=""):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ %s%s" % (name, ("｜" + detail) if detail else ""))
        else:
            bad += 1
            print("❌ %s%s" % (name, ("｜" + detail) if detail else ""))

    d = tempfile.mkdtemp(prefix="cite-")
    p = os.path.join(d, "t.py")
    open(p, "w", encoding="utf-8").write("a = 1\nneedle_here = 2\nb = 3\n")
    r1 = find_anchors(p, ["needle_here"])
    chk("① 唯一锚点 ⇒ 行号可引用", r1["anchors"][0]["count"] == 1 and r1["anchors"][0]["hits"][0]["line"] == 2,
        "line=%s" % r1["anchors"][0]["hits"][0]["line"])
    # ② 反事实：在文件头部插入一行 ⇒ 行号必须 +1，而锚点仍解析得到（证明锚点比行号稳）
    open(p, "w", encoding="utf-8").write("# 新增一行\na = 1\nneedle_here = 2\nb = 3\n")
    r2 = find_anchors(p, ["needle_here"])
    chk("② 反事实：头部插一行 ⇒ 行号 2→3，锚点仍命中（行号会漂，锚点不会）",
        r2["anchors"][0]["hits"][0]["line"] == 3, "line=%s" % r2["anchors"][0]["hits"][0]["line"])
    # ③ 多处出现 ⇒ 必须报 ambiguous
    open(p, "w", encoding="utf-8").write("needle\nx\nneedle\n")
    r3 = find_anchors(p, ["needle"])
    chk("③ 同一锚点 2 处 ⇒ ambiguous=True（行号无分辨力）", r3["anchors"][0]["ambiguous"] is True,
        "count=%d" % r3["anchors"][0]["count"])
    r4 = find_anchors(p, ["不存在的片段"])
    chk("④ 0 处 ⇒ 明确「行号引用失效」，不静默返回空",
        r4["anchors"][0]["count"] == 0 and "失效" in r4["anchors"][0]["note"])
    r5 = find_anchors(os.path.join(d, "无此文件.py"), ["x"])
    chk("⑤ 文件读不到 ⇒ rc=2 明确码（不当作 0 处）", r5.get("rc") == 2 and r5.get("code") == "E_FILE_UNREADABLE")
    # ⑦ arch §六 的活体标本：注释里提到 ≠ 代码里主张。三档必须分开数。
    import tempfile as _tf
    _src = "x = 1  # 这里提到 reply_head\ns = 'reply_head'\nreply_head = 2\n"
    _f = _tf.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8")
    _f.write(_src)
    _f.close()
    _r = find_anchors(_f.name, ["reply_head"])["anchors"][0]
    chk("⑦ 位置三档：同一 count 里分得出 代码/注释/字符串（只拿代码那一档当锚点）",
        _r["count"] == 3 and _r["count_code"] == 1 and _r["count_comment"] == 1 and _r["count_other"] == 1,
        "count=%d code=%d comment=%d other=%d" % (_r["count"], _r["count_code"], _r["count_comment"], _r["count_other"]))
    os.unlink(_f.name)
    chk("⑥ 结果必带 blob 与时刻（否则行号又成了无版本引用）",
        bool(r1.get("blob")) and bool(r1.get("ts")), "blob=%s ts=%s" % (r1.get("blob"), r1.get("ts")))
    print("##CITE_DONE ok=%d bad=%d%s" % (ok, bad, stamp(__file__)))
    return 0 if bad == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("file", nargs="?")
    ap.add_argument("--find", action="append", default=[])
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.file or not a.find:
        print(json.dumps({"ok": False, "rc": 64, "code": "E_ARGS",
                          "why": "用法：cite-anchor.py <file> --find <片段> [--find ...] 或 --selftest"},
                         ensure_ascii=False))
        return 64
    res = find_anchors(a.file, a.find)
    print(json.dumps(res, ensure_ascii=False, indent=1) if "--pretty" in sys.argv else json.dumps(res, ensure_ascii=False))
    return res.get("rc", 0)


if __name__ == "__main__":
    sys.exit(main())
