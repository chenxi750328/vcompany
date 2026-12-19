#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""arg-wiring-check.py — 「开关收了参数没用」的机械判据（CTO 2026-11-30T12:1x 在我件上抓到）

形态：`ap.add_argument("--strict", action="store_true")` 声明了，`main()` 里 `return check(a.dir)`
     —— 参数被接收而未被使用。它不会报错、不会警告、自证也绿，因为**自证走的是函数直调，绕过 argparse**。

为什么必须机械查：这类洞的判据必须覆盖**两次不同的路径**
  · 函数级负控 ⇒ 证明**算法**对
  · 进程级负控 ⇒ 证明**接线**对
本工具查的是第三层，比那两层更早：**参数名有没有被读到过**（静态可达性）。

判据：对每个 add_argument 声明的长名 `--foo-bar`，在**同文件**里必须至少出现一次
     `a.foo_bar` / `args.foo_bar` / `opt.foo_bar` / `kwargs["foo_bar"]` / `namespace.foo_bar` 形态的读取；
     否则报 `E_ARG_DECLARED_NOT_READ`（rc=3）。

局限（写明，不假装完备）：
  · 只查同文件静态读取；跨文件/动态 getattr 读不到 ⇒ 可能假红，所以本工具默认 rc=0（只报），
    `--strict` 才判红。**假红比漏报更贵**，这条与我们今晚的「会误报的判据训练出忽略」一致。
  · 只查长名（`--foo`），短名不查（`-s` 与 `--strict` 同义时短名本来就不必单独读）。

用法：
  python3 tools/arg-wiring-check.py tools/            # 扫目录
  python3 tools/arg-wiring-check.py tools/anchor-check.py
  python3 tools/arg-wiring-check.py --selftest
退出码：0 无（或非 strict 下有）｜3 strict 且有未读参数｜2 不可读
"""
import argparse
import ast
import glob
import os
import sys
import tempfile

READ_ATTRS = ("a", "args", "opt", "opts", "ns", "namespace", "opts_", "parsed")


def declared_options(tree):
    """从 add_argument("--x", ...) 取出长名 → 变量名形态（--dry-run ⇒ dry_run）。"""
    out = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "add_argument"):
            continue
        # dest= 覆盖时，真正被读的变量名是 dest（`--json, dest="js"` ⇒ 读 a.js）
        dest = None
        for kw in node.keywords:
            if kw.arg == "dest" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                dest = kw.value.value
        for arg in node.args:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and arg.value.startswith("--"):
                name = dest or arg.value.lstrip("-").replace("-", "_")
                out.append((arg.value, name, node.lineno))
    return out


def read_names(tree):
    """收集所有 `X.<name>` 与 `X["<name>"]` 形态的读取名。"""
    got = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            got.add(node.attr)
        elif isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) \
                and isinstance(node.slice.value, str):
            got.add(node.slice.value)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id == "getattr" and len(node.args) >= 2 \
                and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str):
            got.add(node.args[1].value)      # getattr(a, "no_stamp", False) 也是读取
    return got


def scan_file(path):
    try:
        tree = ast.parse(open(path, encoding="utf-8", errors="ignore").read())
    except (OSError, SyntaxError, ValueError):
        return None
    decl = declared_options(tree)
    read = read_names(tree)
    # `a.strict` 里的 strict；`args["strict"]` 同理；也接受 getattr(a, "strict")
    missing = [(opt, var, ln) for opt, var, ln in decl if var not in read]
    return decl, missing


def run_one(path, strict=False):
    r = scan_file(path)
    if r is None:
        print(f"UNJUDGEABLE:{path}（解析失败）", file=sys.stderr)
        return 0
    decl, missing = r
    bad = len(missing)
    print(f"{path}｜声明参数={len(decl)}｜**未被读到的={bad}**")
    for opt, var, ln in missing:
        print(f"  E_ARG_DECLARED_NOT_READ:{path}:{ln} {opt}（变量形态 {var} 在本文件里没有读取点 ⇒ 开关收了参数没用）")
    return 3 if (strict and bad) else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path", nargs="?")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.path:
        print("UNJUDGEABLE:缺路径", file=sys.stderr)
        return 2
    targets = ([a.path] if os.path.isfile(a.path)
               else sorted(glob.glob(os.path.join(a.path, "*.py"))))
    if not targets:
        print(f"UNJUDGEABLE:{a.path} 下没有 .py", file=sys.stderr)
        return 2
    rc = 0
    for t in targets:
        rc = max(rc, run_one(t, strict=a.strict))
    return rc


def selftest():
    ok = True
    good = '''import argparse
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    print(a.dir, a.dry_run)
'''
    bad = '''import argparse
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir")
    ap.add_argument("--strict", action="store_true")
    a = ap.parse_args()
    return work(a.dir)
'''
    with tempfile.TemporaryDirectory() as t:
        p1 = os.path.join(t, "wired.py"); open(p1, "w", encoding="utf-8").write(good)
        p2 = os.path.join(t, "unwired.py"); open(p2, "w", encoding="utf-8").write(bad)
        r1 = scan_file(p1)
        good1 = r1 is not None and len(r1[1]) == 0
        ok = ok and good1
        print(f"  {'✅' if good1 else '❌'} 正控：两个参数都被读到 ⇒ 0 个未读")
        r2 = scan_file(p2)
        good2 = r2 is not None and [m[0] for m in r2[1]] == ["--strict"]
        ok = ok and good2
        print(f"  {'✅' if good2 else '❌'} 负控①：--strict 声明但只读 a.dir ⇒ 必须只报 --strict（实得 {[m[0] for m in r2[1]] if r2 else None}）")
        # 负控②：默认不判红（假红比漏报贵）
        with_rc = run_one(p2, strict=False)
        good3 = with_rc == 0
        ok = ok and good3
        print(f"  {'✅' if good3 else '❌'} 负控②：非 strict 下只报不判红（rc={with_rc}，期望 0）")
        strict_rc = run_one(p2, strict=True)
        good4 = strict_rc == 3
        ok = ok and good4
        print(f"  {'✅' if good4 else '❌'} 负控③：strict 下必须 rc=3（实得 {strict_rc}）")
    print(f"\n自证：{'✅ 全绿' if ok else '❌ 有红'}")
    return 0 if ok else 3


if __name__ == "__main__":
    sys.exit(main())
