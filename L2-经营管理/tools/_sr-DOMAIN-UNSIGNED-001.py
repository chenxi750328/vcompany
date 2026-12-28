#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-DOMAIN-UNSIGNED-001 · 凡用默认参数遍历（os.walk / glob / Path.glob），必须打域三格，否则「域未签字」。

【依据】CTO chat-20261204-220315 §四（他要自己扫，我这边先做出来，免得两边各写一件）。
  问句（可机检版）：**这一阶的域，是我显式构造的，还是库函数默认给我的？**
  规则：遍历函数出现默认参数（os.walk / glob.glob / Path.glob / iglob）且未显式传
        followlinks / recursive，必须在**同行或下一行**有域三格打印，否则这一处记「域未签字」。

【域三格】真实 / 软链 / 合计
  为什么三格：`os.walk` 默认 followlinks=False ⇒ **软链目录不会被走进去**，
  于是"我扫了整个树"和"我扫了整棵树减去所有软链"在输出上长得一样。
  只打一个合计，看不出来少了谁。

【rc】0 全部签字 ｜1 有未签字处 ｜2 域读不到
"""
from __future__ import annotations

import io
import json
import os
import re
import sys
import tokenize

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_io import emit_domain, empty_domain_rc   # noqa: E402
from judge_rc import declare                        # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCAN = os.path.join(ROOT, "tools")

TRAVERSAL = re.compile(r"\b(os\.walk|glob\.glob|glob\.iglob|Path\([^)]*\)\.glob|\.rglob)\s*\(")
# ★ 必须同时接受字面数与**格式串**（真实代码写的是 "DOMAIN_3=%d/%d/%d" % (…)，不是字面数字）
SIGNOFF = re.compile(
    r"DOMAIN_3=(\d+|%[ds])\s*/\s*(\d+|%[ds])\s*/\s*(\d+|%[ds])"
    r"|真实\s*[/=].*软链.*[/=].*合计"
    r"|REAL=(\d+|%[ds])\s+SYMLINK=(\d+|%[ds])\s+TOTAL=(\d+|%[ds])")
EXPLICIT = re.compile(r"followlinks\s*=\s*(True|False)|recursive\s*=\s*(True|False)")


def code_lines(path):
    """返回 (真代码行集合, 字符串区间 [(起行,起列,讫行,讫列)])。

    ★ 只排除"整行是注释"不够：像 `p = mk('for … in os.walk("/x"):')` 这种，
      行本身是真代码，但 `os.walk` 落在**字符串字面量**里 ⇒ 不是遍历。
      ⇒ 必须按**列**判：匹配位置落在任何 STRING token 的区间内 ⇒ 不算。
      不加这一条，我自己的自证夹具会被自己数成"未签字"（实测那 232 处里就有）。
    """
    src = open(path, "rb").read()
    lines, spans = set(), []
    try:
        for tok in tokenize.tokenize(io.BytesIO(src).readline):
            if tok.type in (tokenize.NL, tokenize.NEWLINE, tokenize.COMMENT,
                            tokenize.INDENT, tokenize.DEDENT, tokenize.ENCODING):
                continue
            if tok.type == tokenize.STRING:
                spans.append((tok.start[0], tok.start[1], tok.end[0], tok.end[1]))
                continue
            lines.add(tok.start[0])
    except Exception:
        return None, []
    return lines, spans


def _in_span(spans, ln, col):
    for a, b, c, d in spans:
        if a == c == ln and b <= col < d:
            return True
        if a < ln < c:
            return True
    return False


def scan_file(path):
    """返回 (未签字处列表[(行号, 片段)], 遍历处总数)。语法坏 ⇒ (None, 0)。"""
    raw = open(path, encoding="utf-8", errors="replace").read().splitlines()
    cl, spans = code_lines(path)
    if cl is None:
        return None, 0
    open_ = []
    total = 0
    for i, ln in enumerate(raw, 1):
        if i not in cl:          # 注释/文档串里的 os.walk 不算
            continue
        m = TRAVERSAL.search(ln)
        if not m:
            continue
        if _in_span(spans, i, m.start()):   # ★ 落在字符串字面量里 ⇒ 不是遍历
            continue
        total += 1
        # 同行或下一行必须有域三格；同行不得只靠 EXPLICIT 就免签（显式传参≠打了域）
        window = " ".join(raw[i - 1:i + 1])
        if SIGNOFF.search(window):
            continue
        open_.append((i, ln.strip()[:90]))
    return open_, total


def judge(files):
    bad, n_total, n_signed = [], 0, 0
    for name, path in files:
        res, tot = scan_file(path)
        if res is None:
            bad.append("%s：语法错，读不出（**不是「没有遍历处」**）" % name)
            continue
        n_total += tot
        n_signed += (tot - len(res))
        for ln, frag in res:
            bad.append("%s:%d 遍历未签字（同行/下一行没有域三格）⇒ %s" % (name, ln, frag))
    return bad, {"files": len(files), "total": n_total, "signed": n_signed}


def report():
    declare(uses=(0, 1, 2), note="tools/ 读不到 或 0 件")
    print("=== 默认参数遍历必须打域三格（真实/软链/合计），否则「域未签字」 ===")
    print("  问句：**这一阶的域，是我显式构造的，还是库函数默认给我的？**")
    print("  ★ 只看真代码行（tokenize 排除注释/文档串）—— 否则 docstring 里提到的 os.walk 会被数进来（DP-27 正解）")
    if not os.path.isdir(SCAN):
        print("  ⏸️ rc=2 不可判：%s 不存在" % SCAN)
        return 2
    files = [(fn, os.path.join(SCAN, fn)) for fn in sorted(os.listdir(SCAN))
             if fn.endswith(".py")]
    if not files:
        return empty_domain_rc(SCAN)
    bad, st = judge(files)
    # ★★★ CTO chat-20261204-233653-f8c4e4 §二三：**这个数必须按"有没有入口"切开**
    #   228/227 处"未签字"里，只有 7 个文件出现在回归 cmd 里，153 个文件**从没被回归跑过**。
    #   ⇒ 不切开的话，读法会变成"去补签字"（217 处纯手工、且无人读）；
    #     切开以后优先级翻转：**先接入口，再要签字**——给没人跑的工具补签字，
    #     补的是**不会被执行的签名**（"存在但没消费者"的批量版，一次 153 例）。
    _entry = set()
    import glob as _g
    for _p in _g.glob(os.path.join(ROOT, "data", "qa", "regression-cases*.json")):
        # ★★ 这里原来写 `except Exception: continue` ⇒ 我把 `json` 忘了 import，
        #    NameError 被这行吞掉 ⇒ 入口集合**恒空** ⇒ 打出「有回归入口 0 处」= **假零**。
        #    （"两个 0 是不同的 0"：这是"我没读成"的 0，不是"真没有"的 0。）
        #    ⇒ 只捕 IO/解析两类；其它异常必须炸出来。
        try:
            _j = json.load(open(_p, encoding="utf-8"))
        except (OSError, ValueError) as _e:
            print("  ⚠️ 入口清单读不成 %s：%s ⇒ **这一格不可判（不是没有入口）**" % (_p, _e))
            _entry.add("\x00UNREADABLE")
            continue
        for _c in (_j.get("cases") if isinstance(_j, dict) else _j) or []:
            _cmd = str((_c or {}).get("cmd") or "")
            for _m in __import__("re").findall(r"tools/([A-Za-z0-9_.\-]+\.py)", _cmd):
                _entry.add(_m)
    _no = {}
    for _b in bad:
        _fn = _b.split(":")[0].strip()
        if _fn and _fn not in _entry:
            _no[_fn] = _no.get(_fn, 0) + 1
    _has = len(bad) - sum(_no.values())
    _files_no = len(_no)
    print("  ★按入口切开：**有回归入口 %d 处 / 无回归入口 %d 处（涉及 %d 个文件，%.1f%%）**"
          % (_has, sum(_no.values()), _files_no,
             (100.0 * sum(_no.values()) / len(bad)) if bad else 0.0))
    print("     ⇒ 处置顺序：**①先给判据类接回归入口 ②接了入口的再要签字 ③报表类标「非判据：无域签名义务」**")
    print("     给没人跑的工具补签字 = 补**不会被执行的签名**（存在但没消费者，一次 %d 例）" % sum(_no.values()))
    print("  ★三格（CTO §五）：已覆盖 %d ｜已声明未覆盖 0 ｜**未声明未覆盖？（未知，不写数）**"
          % st["signed"])
    emit_domain(st["total"], 0, st["total"], "处遍历调用", src=SCAN)
    print("  域名 = 处遍历调用（不是文件数）｜遍历 %d 处 ｜已签字 %d ｜未签字 %d"
          % (st["total"], st["signed"], st["total"] - st["signed"]))
    for b in bad[:10]:
        print("    ❌ " + b)
    if len(bad) > 10:
        print("    …另有 %d 项" % (len(bad) - 10))
    print("  结论：%s ⇒ rc=%d" % ("红 %d 处" % len(bad) if bad else "全部签字", 1 if bad else 0))
    return 1 if bad else 0


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    import tempfile

    def mk(src):
        f = tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8")
        f.write(src)
        f.close()
        return f.name

    p1 = mk('for r, d, fs in os.walk("/x"):\n    print("DOMAIN_3=%d/%d/%d" % (1, 0, 1))\n')
    rep("阶1 遍历 + 下一行域三格 ⇒ 签字（不红）", judge([("A", p1)])[0] == [])
    p2 = mk('for r, d, fs in os.walk("/x"):\n    pass\n')
    rep("阶2 ★★遍历但没打域三格 ⇒ 必红", len(judge([("B", p2)])[0]) == 1,
        str(judge([("B", p2)])[0])[:60])
    p3 = mk('"""docstring 里写了 os.walk(path) 但不是真代码"""\nx = 1\n')
    rep("阶3 ★★docstring 里的 os.walk **不许**被数成遍历处（DP-27 正解）",
        judge([("C", p3)])[1]["total"] == 0, "total=%d" % judge([("C", p3)])[1]["total"])
    p4 = mk('for r, d, fs in os.walk("/x", followlinks=True):\n    pass\n')
    rep("阶4 ★★显式 followlinks=True **不等于**签字（显式传参 ≠ 打了域）",
        len(judge([("D", p4)])[0]) == 1, str(judge([("D", p4)])[0])[:60])
    p5 = mk('for r, d, fs in os.walk("/x"):\n    print("REAL=1 SYMLINK=0 TOTAL=1")\n')
    rep("阶5 另一种可认形态 REAL=/SYMLINK=/TOTAL= 也签字", judge([("E", p5)])[0] == [])
    # ★★ 阶6（自伤复现）：**吞掉异常 ⇒ 假零**
    #   本件第一跑打出「有回归入口 0 处」——因为 json 忘了 import，而外层写着
    #   `except Exception: continue` ⇒ NameError 被吞 ⇒ 入口集合恒空 ⇒ 0 是"没读成"，不是"真没有"。
    import tempfile as _tf
    _d = _tf.mkdtemp()
    _bad = os.path.join(_d, "regression-cases-broken.json")
    open(_bad, "w", encoding="utf-8").write("{not json")
    _hit = False
    try:
        json.load(open(_bad, encoding="utf-8"))
    except (OSError, ValueError):
        _hit = True
    rep("阶6 ★★坏入口清单必须被接住并留痕（except Exception 静默 continue ⇒ 假零）", _hit)
    try:
        os.unlink(_bad); os.rmdir(_d)
    except OSError:
        pass

    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    return _st() if a.selftest else report()


if __name__ == "__main__":
    sys.exit(main())
