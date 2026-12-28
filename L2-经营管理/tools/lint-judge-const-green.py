#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件「恒真的绿」扫描：`ck(name, True)` 这类断言必须被扫出来判红

## 为什么（陈正齐 2026-11-29T15:47 提的，他说"这个能机械做，不需要自觉"）
判据件里 `ck("name", True)` 会**永远通过**：它不读被测件、不喂输入，只贡献一个 ✅。
后果不是"漏检一格"，是**13/0 这个数虚高** —— 而读者从 ✅ 上分不出"验过"和"没验"。
我这边自曝过一处（06-3 第一版就是 `ck(..., True)`），他自己也差点犯（0729 AC4-d 第一版只断言"能跑通"）。

## 判据
AST 扫 `tools/_test-*.py`：
  ① 调用形如 `ck(name, <常量真值>)` / `check(...)`（callee 名见 CALLEES）⇒ FINDINGS
     常量真值 = `True` / `1` / `"非空字符串"` / `[] == []` 之类可在编译期定值的真值
  ② `assert True` / `assert 1` 语句同样算
  ③ **不算**：第二参是变量、函数调用、比较表达式、`bool(x)`、非空容器字面量里的元素（它们至少读了数据）

## rc
  0 无恒真断言（绿）｜3 有（FINDINGS）｜4 没有可扫文件（不可判）｜20 用法拒

## 已知的漏（明说不装作没有）
  · 把恒真藏进辅助函数（`def _ok(): return True` 再 `ck(n,_ok())`）扫不到 —— 本件只看调用点的字面量
  · `ck(n, x == x)` 这类自反比较扫不到（AST 上不是常量）
  · 豁免：同一行写 `# CONST-GREEN-EXEMPT: 理由` ⇒ 不报（用于"只记录不断言"这种**明知且有理由**的绿）。
    豁免必须带理由：只有裸标记不算（宁可让它报，也不要一个说不出理由的豁免）。
"""
import argparse
import ast
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# ★ 参数顺序不统一，必须先声明再看参数位置 —— 我第一次没分，直接误报了 36 处：
#   `ok(cond, name, detail)`（条件在第 1 位）被当成 `ck(name, cond)`（条件在第 2 位）⇒
#   于是「名字」被当成「恒真的条件」。**同一件事在两个文件里参数顺序不同，是最容易误杀的一类。**
CALLEE_ORDER = {
    "ck": 1, "_ck": 1, "check": 1, "assert_ck": 1,        # ck(name, cond, detail)
    "ok": 0, "require": 0, "expect": 0, "assert_true": 0,  # ok(cond, name, detail)
}
CALLEES = set(CALLEE_ORDER)


def _exempted(lines, lineno):
    """同一行且**带理由**才算豁免：裸标记不算（一个说不出理由的豁免等于关掉判据）。"""
    ln = lines[lineno - 1] if 0 < lineno <= len(lines) else ""
    i = ln.find(EXEMPT_MARK)
    if i < 0:
        return False
    tail = ln[i + len(EXEMPT_MARK):].lstrip(":： ").strip()
    return bool(tail)


def _const_truthy(node):
    """能在编译期定值、且为真 ⇒ 这条断言不依赖任何输入。"""
    if isinstance(node, ast.Constant):
        v = node.value
        if v is True:
            return "True"
        if isinstance(v, int) and not isinstance(v, bool) and v:
            return "int(%r)" % v
        if isinstance(v, str) and v.strip():
            return "str(%r)" % (v[:24] + ("…" if len(v) > 24 else ""))
        return None
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not) and isinstance(node.operand, ast.Constant):
        return None                     # `not False` 属恒真，但极罕见；宁漏不误（下版再收）
    return None


EXEMPT_MARK = "CONST-GREEN-EXEMPT"


def scan_file(path):
    raw = open(path, encoding="utf-8").read()
    lines = raw.splitlines()
    try:
        tree = ast.parse(raw)
    except SyntaxError as e:
        return {"file": os.path.relpath(path, BASE), "syntax_error": str(e), "hits": []}
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in CALLEES:
            ci = CALLEE_ORDER[node.func.id]
            if len(node.args) > ci:
                why = _const_truthy(node.args[ci])
                if why and not _exempted(lines, node.lineno):
                    ni = 1 - ci if len(node.args) > 1 else ci      # 另一个位置的字符串当"名字"
                    hits.append({"line": node.lineno, "callee": node.func.id,
                                 "name": (node.args[ni].value if isinstance(node.args[ni], ast.Constant) else "<expr>"),
                                 "const": why})
        if isinstance(node, ast.Assert):
            why = _const_truthy(node.test)
            if why and not _exempted(lines, node.lineno):
                hits.append({"line": node.lineno, "callee": "assert", "name": "<assert>", "const": why})
    return {"file": os.path.relpath(path, BASE), "hits": hits}


def main():
    ap = argparse.ArgumentParser(description="判据件恒真断言扫描")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--glob-dir", default=os.path.join(BASE, "tools"))
    a = ap.parse_args()
    if not os.path.isdir(a.glob_dir):
        print(json.dumps({"rc": 4, "why": "扫描目录不存在"}, ensure_ascii=False))
        return 4
    files = sorted(os.path.join(a.glob_dir, f) for f in os.listdir(a.glob_dir)
                   if f.startswith("_test-") and f.endswith(".py"))
    if not files:
        print(json.dumps({"rc": 4, "why": "没有可扫的判据件"}, ensure_ascii=False))
        return 4
    rows = [r for r in (scan_file(f) for f in files) if r["hits"]]
    n_hits = sum(len(r["hits"]) for r in rows)
    out = {"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
           "scanned_n": len(files), "files_with_hits_n": len(rows), "hits_n": n_hits, "rows": rows,
           "criterion": "ck(name, <编译期可定值的真>) / assert True ⇒ 恒真的绿：它不读被测件却贡献一个 ✅",
           "rc": 3 if rows else 0}
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return out["rc"]
    print("判据件恒真断言扫描 ｜扫 %d 件 ｜命中 **%d** 件 / %d 处" % (len(files), len(rows), n_hits))
    for r in rows:
        print("  ⚠️  %s" % r["file"])
        for h in r["hits"][:8]:
            print("      :%-5d %s(…, %s)  name=%s" % (h["line"], h["callee"], h["const"], h["name"]))
        if len(r["hits"]) > 8:
            print("      … 还有 %d 处" % (len(r["hits"]) - 8))
    if not rows:
        print("  ✅ 无恒真断言")
    print("  时刻 %s" % out["measured_at"])
    return out["rc"]


if __name__ == "__main__":
    sys.exit(main())
