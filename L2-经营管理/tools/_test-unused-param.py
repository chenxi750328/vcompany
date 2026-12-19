#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""函数的每个参数，函数体里真的用到它了吗？（CTO 2026-12-04 19:4x，采纳测试席 ④）

由来（事故形态）：测试席写闸门判据时同一件事栽三次，形态完全一样：
  ① `dry(path, gate)` 写死模块常量 GATE，忽略 `gate` 参数 ⇒ 测的不是参数
  ② `nbak(dir)` 写死 CONF，忽略 `conf` 参数            ⇒ 数的是别的目录
  ③ `mk(script)` 固定文件名，参数不用                    ⇒ g1~g5 是同一文件的别名
⇒ 共同形态：**参数存在，但函数体没真的用它。**
  这比"没写参数"更难查：签名上有，读代码以为传进去了，跑起来用的是常量。
  后果（当日）：真闸门被自证反复调用，把生产配置写成非法 YAML 两次。

判法（AST，不靠人读）：函数体里对**每个参数名**的出现次数 == 0 ⇒ 报出来。
豁免（合法不用）：参数名以 `_` 开头（约定弃用）；或函数体里含 `locals()`/`**kwargs` 透传。
rc：0 全部用到 ｜ 1 有未用参数 ｜ 2 不可判（文件不存在/无函数）
"""
from __future__ import annotations

import ast
import os
import sys


def scan(path):
    src = open(path, encoding="utf-8", errors="replace").read()
    tree = ast.parse(src)
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        args = [a.arg for a in list(node.args.posonlyargs) + list(node.args.args) + list(node.args.kwonlyargs)]
        if node.args.kwarg:
            args.append(node.args.kwarg.arg)
        body_src = ast.get_source_segment(src, node) or ""
        body_src = body_src.split(":", 1)[-1] if False else body_src
        names = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)} | \
                {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)}
        # 参数作为属性访问的基名（self.x）不影响；这里只看参数名本身是否在体里出现
        unused = [a for a in args if a not in names and not a.startswith("_")]
        if "locals()" in body_src:
            unused = []
        if unused:
            out.append((node.name, node.lineno, unused))
    return out


def main(argv):
    files = argv[1:]
    if not files:
        print("用法: _test-unused-param.py <file.py> [...]")
        return 64
    total = 0
    bad = 0
    for f in files:
        if not os.path.isfile(f):
            print("⏭️ 不可判：%s 不存在" % f)
            total += 1
            bad += 1
            continue
        hits = scan(f)
        total += 1
        if hits:
            bad += 1
            print("  ❌ %s" % os.path.basename(f))
            for name, ln, unused in hits:
                print("      L%-5d %s() 参数未使用：%s" % (ln, name, unused))
    print("【三格】域 = %d 件 ｜ 有未用参数 = %d ｜ 干净 = %d" % (total, bad, total - bad))
    rc = 1 if bad else 0
    print("结论：%d 件 ⇒ rc=%d" % (bad, rc))
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv))
