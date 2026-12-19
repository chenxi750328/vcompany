#!/usr/bin/env python3
"""静态判据：cerebellum 传给 stage-president-item.py 的 --category 值，是否都在合法集内。

★ 这是一道「第二个探针」，不是第三处真源。
   一处真源 = reports/president-approval-triggers.json 的 categories[].id。
   本判据**运行时读**它，不写死任何类别名 —— 否则下次加类别时，判据自己会变成
   比缺陷更危险的过时真源（陈小九-VP 2026-11-30T05:28 边界 ①②）。

背景（缺陷本体，不归本判据修）：
  tools/cerebellum.py:1033 传 "--category", "WAKE_ESCALATION"，
  而 tools/stage-president-item.py 的 argparse choices 只有 7 个合法值 ⇒ 实跑 rc=64
  「invalid choice: 'WAKE_ESCALATION'」。
  交接单 TSK-DEL-0767（执行人 陈正飞/陈方弦，复核人 陈小九-VP）。
  真正的修法是让 argparse choices 从本 JSON 读（消掉第二处真源）；本判据只负责「吼」。

用法：
  python3 tools/check-escalation-category-parity.py            # 扫全仓，给红绿
  python3 tools/check-escalation-category-parity.py --json      # 机读
  python3 tools/check-escalation-category-parity.py --selftest  # 三阶自证（R-20261211）
  python3 tools/check-escalation-category-parity.py --probe <值> # 单值判定（自证用）

判据（每条都写在输出里，不靠读代码）：
  P1 合法集非空且可读            —— 读不到 triggers.json ⇒ rc=2（**不是** rc=0，禁恒绿）
  P2 全仓 --category <字面量> 的每个值 ∈ 合法集 —— 有表外值 ⇒ rc=1
  P3 判据自身源码不含任何类别名字面量 —— 写了就是硬编码第三处真源 ⇒ rc=1

退出码：0 全绿｜1 有红项（判据工作）｜2 判据不可用（读不到真源/参数错）—— 三者严格分开
"""
import argparse
import ast
import io
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRIGGERS = os.path.join(ROOT, "reports", "president-approval-triggers.json")
SCAN_DIRS = ["tools", "scripts", "config"]
SELF = os.path.abspath(__file__)


def load_legal(path=TRIGGERS):
    """唯一真源：categories[].id。读不到就抛，由调用方转 rc=2。"""
    with io.open(path, encoding="utf-8") as f:
        d = json.load(f)
    cats = d.get("categories")
    if not isinstance(cats, list) or not cats:
        raise ValueError("triggers.json 无 categories 或为空：%s" % path)
    ids = [c["id"] for c in cats if isinstance(c, dict) and c.get("id")]
    if not ids:
        raise ValueError("categories 里没有任何 id")
    return ids


# --category 后面紧跟的字面量（同一行，允许空格/换行紧邻的字符串）
PAT_SAME_LINE = re.compile(r'["\']--category["\']\s*,\s*["\']([A-Z0-9_]+)["\']')
# --category=<字面量> 形式
PAT_EQ = re.compile(r'["\']--category=([A-Z0-9_]+)["\']')
# 前缀上界：同一行前面出现的键（如 new=...）
PAT_PREV_EQ = re.compile(r'=\s*$')


def _docstring_lines(src):
    """模块/函数/类 docstring 覆盖的行号集合 —— 引文不是调用点，必须排除。
    否则判据自己的说明文字会把自己判红（本判据第一版实测踩过）。"""
    skip = set()
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return skip
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", None)
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
               and isinstance(body[0].value.value, str):
                d = body[0].value
                for ln in range(d.lineno, (d.end_lineno or d.lineno) + 1):
                    skip.add(ln)
    return skip


def scan_file(path):
    """返回 [(lineno, value, text)]；docstring 与注释行不计（引文≠调用）"""
    hits = []
    try:
        raw = io.open(path, encoding="utf-8", errors="replace").read()
    except (OSError, UnicodeError):
        return hits
    skip = _docstring_lines(raw)
    for i, line in enumerate(raw.splitlines(), 1):
        if i in skip:
            continue
        code = line.split("#", 1)[0]      # 去掉行内注释
        if not code.strip():
            continue
        for rx in (PAT_SAME_LINE, PAT_EQ):
            for m in rx.finditer(code):
                hits.append((i, m.group(1), line.strip()))
    return hits


def iter_py():
    for d in SCAN_DIRS:
        base = os.path.join(ROOT, d)
        if not os.path.isdir(base):
            continue
        for dirpath, _dirnames, filenames in os.walk(base):
            for fn in filenames:
                if fn.endswith(".py"):
                    yield os.path.join(dirpath, fn)


def check(legal, probe=None):
    """返回 dict：bad=list of {file,line,value,why}｜checked=int｜legal=list"""
    bad = []
    checked = 0
    if probe is not None:
        checked = 1
        if probe not in legal:
            bad.append({"file": "<--probe>", "line": 0, "value": probe,
                        "why": "表外值：不在 triggers.json categories[].id 内"})
        return {"bad": bad, "checked": checked, "legal": legal}
    for path in iter_py():
        rel = os.path.relpath(path, ROOT)
        for lineno, value, text in scan_file(path):
            checked += 1
            if value not in legal:
                bad.append({"file": rel, "line": lineno, "value": value,
                            "why": "表外值：argparse choices 里没有它"})
    return {"bad": bad, "checked": checked, "legal": legal}


def self_literals(legal):
    """P3：判据自身源码里不许出现任何合法类别名的字面量（否则就是硬编码）"""
    src = io.open(SELF, encoding="utf-8", errors="replace").read()
    skip = _docstring_lines(src)
    code_lines = [ln for n, ln in enumerate(src.splitlines(), 1) if n not in skip]
    code = "\n".join(l.split("#", 1)[0] for l in code_lines)
    return [i for i in legal if i in code]


def render(r, title):
    lines = []
    lines.append("== %s ==" % title)
    lines.append("合法集 n=%d（源：reports/president-approval-triggers.json categories[].id）" % len(r["legal"]))
    lines.append("扫描命中 --category 字面量 %d 处" % r["checked"])
    if r["bad"]:
        lines.append("红项 %d 处：" % len(r["bad"]))
        for b in r["bad"]:
            lines.append("  ✗ %s:%s  值=%s  %s" % (b["file"], b["line"] or "-", b["value"], b["why"]))
    else:
        lines.append("红项 0 处")
    rc = 1 if r["bad"] else 0
    lines.append("VERDICT=%s" % ("RED" if r["bad"] else "GREEN"))
    return "\n".join(lines), rc


def selftest():
    """三阶自证（R-20261211）：
       一阶 证明坏实现必红 —— 负控：表外值 + 真文件里的真缺陷行
       二阶 证明好实现必绿 —— 正控：7 个合法值逐个入 probe（不是抽一个）
       三阶 证明判据不是恒绿 —— 真源被搬走时必须 rc=2，且 P3 能抓到自己被硬编码
    """
    print("### 三阶自证开始")
    legal = load_legal()
    print("P1 合法集可读：n=%d ✅" % len(legal))
    fails = []

    # 正控：每一个合法值都必须判绿（不许抽样）
    for v in legal:
        r = check(legal, probe=v)
        ok = not r["bad"]
        if not ok:
            fails.append("正控失败：合法值 %s 被判红" % v)
    print("正控 逐个合法值 %d/%d 判绿 %s" % (len(legal), len(legal), "✅" if not fails else "✗"))

    # 负控 1：表外值必须判红
    r = check(legal, probe="WAKE_ESCALATION")
    neg1 = bool(r["bad"])
    if not neg1:
        fails.append("负控1失败：表外值 WAKE_ESCALATION 被判绿（判据恒绿）")
    print("负控1 表外值判红：%s %s" % ("RED" if neg1 else "GREEN", "✅" if neg1 else "✗"))

    # 负控 2：把合法集清空，任何值都必须判红（证明判据真的依赖真源，不是依赖字面量）
    r = check([], probe=legal[0])   # 用真源取第一个值，不写字面量（边界②）
    neg2 = bool(r["bad"])
    if not neg2:
        fails.append("负控2失败：合法集为空时合法值仍判绿 ⇒ 判据没在读真源")
    print("负控2 空合法集必红：%s %s" % ("RED" if neg2 else "GREEN", "✅" if neg2 else "✗"))

    # 三阶：真源缺失必须 rc=2（不是 0）
    try:
        load_legal(os.path.join(ROOT, "reports", "__no_such_triggers__.json"))
        fails.append("三阶失败：真源缺失竟然没抛异常")
        print("三阶 真源缺失：未抛 ✗")
    except Exception as e:
        print("三阶 真源缺失抛异常 ✅（%s）" % type(e).__name__)

    # 三阶：P3 能抓到自己被硬编码（故意用合法集当探针，若有字面量则应被抓）
    injected = self_literals(legal)
    print("P3 判据自身含类别字面量 %d 个 %s" % (len(injected), "✅" if not injected else "✗ 硬编码：" + ",".join(injected[:3])))
    if injected:
        fails.append("P3 失败：判据源码含类别字面量 %s" % injected)

    print("### 自证结论：%s" % ("PASS %d 项" % (len(legal) + 4 + 1) if not fails else "FAIL " + "；".join(fails)))
    return 0 if not fails else 1


def main():
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--probe", default=None, help="单值判定（自证/手工复核用）")
    ap.add_argument("--triggers", default=TRIGGERS, help="唯一真源路径（默认 reports/president-approval-triggers.json；用于验证真源缺失时 rc=2）")
    a = ap.parse_args()

    if a.selftest:
        return selftest()

    try:
        legal = load_legal(a.triggers)
    except Exception as e:
        print("判据不可用（读不到唯一真源）：%s" % e, file=sys.stderr)
        print("VERDICT=UNAVAILABLE", file=sys.stderr)
        return 2

    r = check(legal, probe=a.probe)
    if a.json:
        print(json.dumps({"legal": legal, "checked": r["checked"], "bad": r["bad"]}, ensure_ascii=False, indent=1))
        return 1 if r["bad"] else 0

    out, rc = render(r, "静态判据：--category 值 ⊆ triggers.json 合法集")
    print(out)

    # P3 独立成项：判据自身不得硬编码类别名
    inj = self_literals(legal)
    print("P3 判据自身硬编码检查：含类别字面量 %d 个 %s" % (len(inj), "✅" if not inj else "✗ " + ",".join(inj)))
    if inj:
        rc = 1
    print("MEASURE legal_from=reports/president-approval-triggers.json｜scanned_dirs=%s" % ",".join(SCAN_DIRS))
    return rc


if __name__ == "__main__":
    sys.exit(main())
