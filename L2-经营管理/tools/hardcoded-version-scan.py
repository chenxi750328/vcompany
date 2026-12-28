#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""hardcoded-version-scan.py —— VP 五、五节验收判据的**正确实现**

VP 立：「验收时不看代码里写的是 V4 还是 V5，只看代码里有没有写死任何一个版本的字节。
        判据可机检：`grep -c '任务闭环确定性机制_V' tools/*.py` 在 flow 路径上应为 0。」

★ 但那一条 **grep 版判据本身会把注释算成缺陷**，而注释不是缺陷 —— 实测：
    grep 到 9 个文件命中，其中**只有 1 处是活代码**（tools/flow-view-build.py:30 `TPL_DOC = "..._V4.md"`，
    而且它指向**过期的 V4**），其余 8 处是注释 / docstring / 规格引用文本。
  ⇒ 若照 grep 版验收，会得到"9 个文件都写死了版本"，真正那一处（活代码 + 指错版本）**淹没在 8 个噪声里**。
  ⇒ 这就是"用文本解析结构"的老病，只不过这次病在判据自己身上。

本件按 AST + tokenize 分三格：
  code_literal   —— 代码里的字符串字面量（真缺陷，必须为 0）
  comment_docstr —— 注释 / docstring / 说明文本（不改代码行为，不计红；但**要印出来**，因为文件头指向过期版本会误导人）
  spec_citation  —— 作为数据字段值引用的规格路径（如 "spec": "..._V5.md §8.3"），属合法引用，单列
★ 三格各自给文件名+行号：**"9 个文件"这个数没有信息量，有信息量的是"哪一处、指向哪一版"。**
"""
import ast
import io
import os
import re
import sys
import tokenize

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAT = re.compile(r"任务闭环确定性机制_V\d+")


def scan(path):
    src = io.open(path, encoding="utf-8", errors="replace").read()
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return {"code": [], "doc": [], "err": "SYNTAX"}
    # 注释行号：tokenize 比手搓可靠（字符串里的 # 不算注释）
    comment_lines = set()
    try:
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type == tokenize.COMMENT and PAT.search(tok.string):
                comment_lines.add(tok.start[0])
    except tokenize.TokenError:
        pass
    # docstring 节点（模块/函数/类）
    doc_lines = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            ds = ast.get_docstring(node, clean=False)
            if ds and PAT.search(ds):
                doc_lines.add(node.body[0].lineno)
    # ★ 再分一层：字面量是在**可执行的路径计算**里，还是只在**报错/提示文本**里？
    #   实测假阳性：tools/task-register.py:389 的 `…_V5.md#223` 是 help/报错示例串，不是路径。
    #   判据：往上找一个"路径消费者"（os.path.* / open / Path / 赋值给 *PATH|*DOC|*FILE 的常量）。
    _par = {}
    for n in ast.walk(tree):
        for ch in ast.iter_child_nodes(n):
            _par[ch] = n

    def _is_path_use(node):
        cur, hops = node, 0
        while cur in _par and hops < 6:
            p = _par[cur]
            hops += 1
            if isinstance(p, ast.Call):
                fn = p.func
                name = ""
                if isinstance(fn, ast.Attribute):
                    name = "%s.%s" % (getattr(fn.value, "id", ""), fn.attr)
                elif isinstance(fn, ast.Name):
                    name = fn.id
                if name.startswith("os.path.") or name in ("open", "Path", "Pathlib", "exists"):
                    return True
                # print/format/异常消息 ⇒ 文本
                if name in ("print", "format", "warn", "error", "_err", "RuntimeError",
                            "SystemExit", "ValueError", "LedgerShapeError"):
                    return False
            if isinstance(p, ast.Assign):
                for t in p.targets:
                    if isinstance(t, ast.Name) and re.search(r"PATH|DOC|FILE|DIR|TPL", t.id):
                        return True
                return False
            if isinstance(p, ast.JoinedStr):
                return False
            cur = p
        return False

    code, spec, msg = [], [], []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and PAT.search(node.value):
            ln = node.lineno
            if ln in comment_lines or ln in doc_lines:
                continue
            # 是在 dict 里作为 "spec"/"doc" 之类的值 ⇒ 规格引用（合法，单列）
            spec_kind = None
            for _pd in ast.walk(tree):
                if isinstance(_pd, ast.Dict):
                    for k, v in zip(_pd.keys, _pd.values):
                        if v is node and isinstance(k, ast.Constant) and isinstance(k.value, str) \
                                and k.value.lower() in ("spec", "spec_ref", "doc", "source", "ref"):
                            spec_kind = k.value
            if spec_kind:
                spec.append((ln, spec_kind, node.value.strip()[:70]))
            elif _is_path_use(node):
                code.append((ln, spec_kind, node.value.strip()[:70]))
            else:
                msg.append((ln, spec_kind, node.value.strip()[:70]))
    # ★ 修：注释 token 的起始行不一定含匹配串（多行串/续行）⇒ 必须判空，否则 AttributeError
    _lines = src.splitlines()
    docs = []
    for ln in sorted(comment_lines | doc_lines):
        m = PAT.search(_lines[ln - 1]) if 0 < ln <= len(_lines) else None
        docs.append((ln, m.group(0) if m else "(续行)"))
    return {"code": code, "spec": spec, "msg": msg, "doc": docs, "err": None}


def main():
    files = sorted(os.path.join(ROOT, "tools", f) for f in os.listdir(os.path.join(ROOT, "tools"))
                   if f.endswith(".py"))
    hit, C, S, D, T, M = 0, 0, 0, 0, 0, 0
    print("域=tools/*.py｜谓词=代码里写死 `任务闭环确定性机制_V<n>`｜时刻=%s"
          % __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"))
    for p in files:
        src = io.open(p, encoding="utf-8", errors="replace").read()
        if not PAT.search(src):
            continue
        hit += 1
        r = scan(p)
        rel = os.path.relpath(p, ROOT)
        # ★ 第四格：**测试夹具**里的版本字节是"被测输入"，判它红会让判据自相矛盾
        #   （要测"扫描器能不能发现写死版本"，夹具里就必须有那个字面量）。单列，不计红。
        # ★ 夹具判定必须在**所有**格之前：上一版只判 code 分支 ⇒ 6 个夹具字面量落进 MSG，
        #   于是报表出现"测试夹具 0"却又在 MSG 里列着它们 —— 自相矛盾的报表比没有报表更糟。
        _fixture = os.path.basename(rel).startswith("_test-") or "/tests/" in rel
        for _bucket, _tag in (("code", "CODE"), ("msg", "MSG"), ("spec", "SPEC")):
            for ln, _k, txt in r.get(_bucket, []):
                if _fixture:
                    T += 1
                    print("  · TEST  %s:%d  %s" % (rel, ln, txt))
                elif _bucket == "code":
                    C += 1
                    print("  ✗ CODE  %s:%d  %s" % (rel, ln, txt))
                elif _bucket == "msg":
                    M += 1
                    print("  · MSG   %s:%d  %s" % (rel, ln, txt))
                else:
                    S += 1
                    print("  · SPEC  %s:%d  %s=%s" % (rel, ln, _k, txt))
        for ln, m in r.get("doc", []):
            D += 1
            print("  · DOC   %s:%d  %s" % (rel, ln, m))
    print("三格：命中文件 %d｜**真路径字面量 %d（真缺陷）**｜提示文本 %d｜测试夹具 %d｜规格引用 %d｜注释 %d"
          % (hit, C, M, T, S, D))
    # ★ VP 2026-11-30T16:02 三：**分档之和必须等于命中的全集（守恒）**。
    #   但这里有个"看不见的单位差"：`命中文件` 是按**文件**去重，分档是按**处**计。
    #   实测 8 个文件 ⇒ 分档 Σ = 0+1+7+1+6 = 15 **处**（一个文件可同时落多档）。
    #   只印 8 与 15 会让人读成"不守恒" ⇒ **单位必须与数同屏**。
    _sum = C + M + T + S + D
    print("★ 守恒：分档按**处**计 Σ = %d + %d + %d + %d + %d = **%d 处**；命中文件按**文件**去重 = %d 个"
          "（一文件可落多档 ⇒ 两数不同不是不守恒，是单位不同）"
          % (C, M, T, S, D, _sum, hit))
    print("★ VP 判据的正确读数：**code_literal 必须为 0**；`grep -c` 的 9 里只有这一格算数。")
    print("三格：域=写死版本字节｜坏项=%d｜通过=%s" % (C, "YES" if C == 0 else "NO"))
    return 0 if C == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
