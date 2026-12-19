#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据自检（静态）：扫「判据/夹具」脚本，挑出**可能给假绿**的三种写法

为什么（陈方弦 2026-11-26）：
  今天同一个病在三处被独立撞到 ——
    ① 陈小九：反例脚本打印「结论 FAIL」却 rc=0（没有把结论接到退出码）
    ② 陈方思：head-sha-count 的汇总行写成 `print("5/5 全绿")`，实际判了 6 向 ⇒ 多/少都不报
    ③ 我自己：rc锚复算件**根本没有退出码**，打印完就 rc=0
  ⇒ 所以这不该靠"每次想起来查"，要机扫。

三种可能给假绿的写法（本工具静态识别）：
  A. 无退出码：全文没有 sys.exit / raise SystemExit / exit( ⇒ 进程恒 0
  B. 恒 0 退出：结尾是无条件 sys.exit(0) / return 0，且没有由失败数派生
  C. 硬编码汇总：print 里出现字面 "N/N" 或 "全绿/PASS/通过" 而同一行没有 len(...) 或变量

判据自带反例（--selftest）：工具必须能把四种合成样本判对（无退出码/恒0/硬编码/正常），
任一错 ⇒ rc=2 判"判据失效"，而不是红。

退出码：0 = 无命中｜1 = 有命中（可疑脚本）｜2 = 判据自身失效/用法错
用法：
  python3 tools/judge-selfcheck.py            # 扫默认目录
  python3 tools/judge-selfcheck.py --root reports/evidence --json
"""
import ast
import glob
import json
import os
import re
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_ROOTS = [
    os.path.join(BASE, 'reports', 'evidence'),
    os.path.join(BASE, 'data', 'chenfangsi', 'outbox', 'predicates'),
    os.path.join(BASE, 'data', 'chenfangxian', 'outbox', 'predicates'),
]
EXIT_RE = re.compile(r'\b(sys\.exit|raise\s+SystemExit|\bexit)\s*\(')
DERIVED_RE = re.compile(r'(sys\.exit\(|return\s+)(0\s+if\b[^)]*else\s+[12]|bad\b|failed\b|not\s+ok\b|len\()')
SUMMARY_RE = re.compile(r'print\s*\(')
LITERAL_NN = re.compile(r'["\'][^"\']*?\b(\d+)\s*/\s*(\d+)\b')
VERDICT_WORD = re.compile(r'全绿|PASS|通过|OK\b')
VERDICT_DECL = re.compile(r'PASS|FAIL|全绿|❌|✅|判据|断言|自测')
DERIVE_TOKEN = re.compile(r'len\(|\bbad\b|\bfailed\b|\bn_ok\b|\bok_n\b|\{\}|%s|%\(')


def analyse(src, require_verdict=True):
    """返回 {'flags':[A/B/C...], 'notes':[...]}"""
    flags, notes = [], []
    declares = bool(VERDICT_DECL.search(src))
    if not EXIT_RE.search(src):
        if declares or not require_verdict:
            flags.append('A 无退出码')
    else:
        # B：所有 exit 调用的实参都为空或字面 0 ⇒ 进程在任何情况下都退 0
        args = [m for m in re.finditer(r'(?:sys\.exit|\bexit|return)\s*\(?([^)\n]*)', src)]
        vals = []
        for m in args:
            v = (m.group(1) or '').strip().strip('()').strip()
            if v.startswith('0 if') or v.startswith('bad') or v.startswith('failed') or v.startswith('len('):
                vals.append('derived')
            elif v == '' or v == '0':
                vals.append('zero')
            else:
                vals.append('other')
        if vals and all(v == 'zero' for v in vals):
            flags.append('B 恒 0 退出')
        elif 'derived' not in vals and EXIT_RE.search(src):
            notes.append('退出码未见「由失败数派生」形态（人工确认）')
    # C：硬编码汇总 —— **用 AST 只看 print 的字面量**，不看注释/文档字符串
    #    （我第一版用正则扫全文，结果把我自己注释里引用的坏例子 `print("5/5 全绿")` 也报了 ——
    #      与陈小九的 format_gate 标记劫持同族：**「提到」与「是」在纯文本里无法区分**）
    C1 = re.compile(r'(\d+\s*/\s*\d+\s*(?:PASS|全绿|通过|全过)|(?:PASS|全绿|通过|全过)[^\n]{0,6}\d+\s*/\s*\d+)')
    hits = []
    try:
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == 'print'):
                continue
            for arg in node.args:
                parts = []
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    parts.append(arg.value)
                elif isinstance(arg, ast.JoinedStr):
                    for v in arg.values:
                        if isinstance(v, ast.Constant) and isinstance(v.value, str):
                            parts.append(v.value)
                if any(C1.search(t) for t in parts):
                    hits.append(node.lineno)
    except SyntaxError:
        notes.append('AST 解析失败（语法错误？）⇒ C 规则未生效')
    if hits:
        flags.append('C 硬编码汇总(行 %s)' % ','.join(map(str, sorted(set(hits))[:4])))
    return {'flags': flags, 'notes': notes}


SAMPLES = {
    'A 无退出码': 'print("4/4 通过")\n',
    'B 恒 0': 'bad=1\nif bad: print("❌")\nsys.exit(0)\n',
    'C 硬编码': 'print("5/5 全绿")\nsys.exit(0)\n',
    '正常': 'bad=0\nprint(f"{2-bad}/2 通过")\nsys.exit(0 if bad==0 else 1)\n',
}


# exit 可能出现在行首，也可能跟在 ; / then / else / && 后面（单行 if-else）
SH_EXIT = re.compile(r'(?:^|[;&]|\bthen\b|\belse\b)\s*exit\s+"?([0-9]+|\$[\w{(][^\s"]*)"?', re.M)
SH_VERDICT = re.compile(r'FAIL|PASS|全绿|❌|✅|判据|结论')


def analyse_sh(src):
    """shell 判据：A' 无失败退出（只 exit 0 或没有 exit）；C' echo 里字面 N/N + 结论词"""
    flags = []
    exits = SH_EXIT.findall(src)
    nonzero = [e for e in exits if (e.isdigit() and e != '0') or not e.isdigit()]
    if SH_VERDICT.search(src) and not nonzero:
        flags.append("A' 无失败退出（只 exit 0 或无 exit）")
    C1 = re.compile(r'(\d+\s*/\s*\d+\s*(?:PASS|全绿|通过)|(?:PASS|全绿|通过)[^\n]{0,8}\d+\s*/\s*\d+)')
    hit = [i for i, ln in enumerate(src.split('\n'), 1)
           if re.search(r'\becho\b', ln) and C1.search(ln)]
    if hit:
        flags.append("C' 硬编码汇总(行 %s)" % ','.join(map(str, hit[:4])))
    return {'flags': flags, 'notes': []}


def selftest():
    bad = 0
    for name, src in SAMPLES.items():
        r = analyse(src)
        flagged = bool(r['flags'])
        expect = name != '正常'
        ok = flagged == expect
        bad += 0 if ok else 1
        print(f"  {'✅' if ok else '❌'} {name:10} flags={r['flags']}")
    print(f" 自测 {len(SAMPLES) - bad}/{len(SAMPLES)} 判对")
    return 0 if bad == 0 else 2


def main():
    ap = _UP()
    ap.add_argument('--root', action='append', default=None)
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--all-scripts', action='store_true')
    ap.add_argument('--no-verdict-filter', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    roots = a.root or DEFAULT_ROOTS
    files = []
    for r in roots:
        p = r if os.path.isabs(r) else os.path.join(BASE, r)
        files += sorted(glob.glob(os.path.join(p, '*.py')))
        files += sorted(glob.glob(os.path.join(p, '*.sh')))
    rows = []
    for f in files:
        try:
            src = open(f, encoding='utf-8', errors='replace').read()
        except Exception:
            continue
        r = (analyse_sh(src) if f.endswith('.sh')
             else analyse(src, require_verdict=not a.no_verdict_filter))
        if r['flags']:
            rows.append({'file': os.path.relpath(f, BASE), 'flags': r['flags'], 'notes': r['notes']})
    if a.json:
        print(json.dumps({'scanned': len(files), 'flagged': rows}, ensure_ascii=False, indent=1))
    else:
        print(f" 扫描 {len(files)} 个判据/夹具脚本｜命中 {len(rows)} 个")
        for x in rows:
            print(f"  ❌ {x['file']}  ← {'；'.join(x['flags'])}")
            for n in x['notes']:
                print(f"      · {n}")
        print(" 说明：静态只给**候选**，必须跑一次确认（静态看不见「运行时恒 0」与「分支里 exit(0)」）")
    return 0 if not rows else 1


if __name__ == '__main__':
    sys.exit(main())
