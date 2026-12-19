#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-ag-chat-delivery-census.py —— “所有 ag-chat 调用点都声明了 --delivery”的机械判据（TSK-DEL-0888 ④）

背景（TSK-DEL-0888）：2026-12-01 05:18 的 e7b98f13 把 `--delivery` 改成**必填无默认**，
但只扫了 `grep 'ag-chat.py send'` 这一种写法 ⇒ 漏掉 `agchat, "send"` 这类变量写法，
DP 心跳 STEP0-HEARTBEAT 每 1800s rc=14 静默失败（queue.jsonl 04:58~06:18 连续 6 条 failed）。

判据（负控思想）：**扫“命令被构造的所有写法”，不是扫“我以为的那一种”**。
本件用 AST 而不是 grep —— grep 分不清“命令行”与“讲到命令行的注释/文档字符串”
（历史上 health-probe.py:393 / ag-chat-digest-flush.py:6 就是这么被误数的）。

识别规则：
  ① 只看 Python 真调用：subprocess.run/Popen/call/check_output/check_call
  ② argv 是内联列表，或一个被赋值为列表的名字（`cmd = [...]` / `argv = [...]`）
  ③ 该列表里出现工具路径常量（值含 `ag-chat.py`）或工具名常量（AGCHAT/TOOL/agchat…）
     同名常量的值必须含 `ag-chat.py`，避免把 ag-chat-digest-flush.py 误判成 ag-chat
  ④ 列表元素里有 `send` 子命令（本判据只覆盖发送侧）
  ⑤ 允许 `+=` 追加（ag-chat-scanned.py 用 `argv += [...]` 加参数）

告警：**排除 `_test-*` / `_tmp-*` / ag-chat.py 本体**（自测夹具会用 AG_CHAT_DELIVERY 进程级声明，
属兼容路径；不在本判据的“生产调用点”域内）。

退出码：0=全部调用点都有 --delivery；1=有缺（逐个列出，可直接当 ④ 的机械清单）
用途：`python3 tools/_test-ag-chat-delivery-census.py`
"""
from __future__ import annotations
import ast
import glob
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CALLS = {"run", "Popen", "call", "check_output", "check_call"}


def _is_agchat_value(node) -> bool:
    try:
        return "ag-chat.py" in ast.unparse(node)
    except Exception:                                          # noqa: BLE001
        return False


def _resolve_aliases(consts: dict) -> set:
    """名字 → 值里含 ag-chat.py；沿别名链闭合（`agchat = AGCHAT` 这种也要认）。"""
    names = {k for k, v in consts.items() if _is_agchat_value(v)}
    changed = True
    while changed:
        changed = False
        for k, v in consts.items():
            if k in names:
                continue
            if any(isinstance(n, ast.Name) and n.id in names for n in ast.walk(v)):
                names.add(k)
                changed = True
    return names


def _collect(tree):
    """按行号记录名字的列表赋值与 += 追加（供“取调用点之前最近一次赋值”用）。"""
    lists, appends, consts = {}, {}, {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    consts[t.id] = n.value
                    if isinstance(n.value, ast.List):
                        lists.setdefault(t.id, []).append((n.lineno, n.value))
        elif isinstance(n, ast.AugAssign) and isinstance(n.target, ast.Name) and isinstance(n.op, ast.Add):
            if isinstance(n.value, ast.List):
                appends.setdefault(n.target.id, []).append((n.lineno, n.value.elts))
    return lists, appends, consts


def _argv_elts(name, call_line, lists, appends):
    """取调用点之前最近一次赋值，并按顺序并入其后的 += 元素（位置敏感，避免把同名变量张冠李戴）。"""
    cands = [x for x in lists.get(name, []) if x[0] < call_line]
    if not cands:
        return None
    base_line, base = max(cands, key=lambda x: x[0])
    elts = list(base.elts)
    for line, extra in sorted(appends.get(name, []), key=lambda x: x[0]):
        if base_line < line < call_line:
            elts += extra
    return elts


def scan(path: str):
    src = open(path, encoding="utf-8").read()
    tree = ast.parse(src)
    lists, appends, consts = _collect(tree)
    tool_names = _resolve_aliases(consts)
    out = []
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in CALLS):
            continue
        if not n.args:
            continue
        arg = n.args[0]
        if isinstance(arg, ast.List):
            elts = arg.elts
            where = f"{path}:{n.lineno}"
        elif isinstance(arg, ast.Name):
            elts = _argv_elts(arg.id, n.lineno, lists, appends)
            if elts is None:
                continue
            where = f"{path}:{n.lineno}（argv={arg.id}）"
        else:
            continue
        texts = []
        for e in elts:
            if isinstance(e, ast.Constant) and isinstance(e.value, str):
                texts.append(e.value)
            elif isinstance(e, ast.Name):
                texts.append(e.id)
        if "send" not in texts:
            continue
        is_tool = any(
            (isinstance(e, ast.Name) and e.id in tool_names)
            or "ag-chat.py" in ast.unparse(e)
            for e in elts)
        if not is_tool:
            continue
        out.append((where, "--delivery" in texts))
    return out


def main() -> int:
    hits, missing = [], []
    for p in sorted(glob.glob(os.path.join(ROOT, "tools", "*.py"))):
        base = os.path.basename(p)
        if base == "ag-chat.py" or base.startswith("_test-") or base.startswith("_tmp-"):
            continue
        try:
            rows = scan(p)
        except SyntaxError as e:
            print(f"  ⚠ 语法错（跳过）：{base}: {e}")
            continue
        for where, ok in rows:
            hits.append(where)
            if not ok:
                missing.append(where)
    print("调用点清单（AST；注释/文档字符串天然不计）：")
    for w in hits:
        print("  %s  delivery=%s" % (w, "缺" if w in missing else "有"))
    print(f"\n合计 {len(hits)} 处｜缺 --delivery {len(missing)} 处")
    if missing:
        print("❌ 缺 --delivery（会 rc=14 E_DELIVERY_REQUIRED）：")
        for w in missing:
            print("   ", w)
        return 1
    print("✅ 全部调用点都显式声明了 --delivery")
    return 0


if __name__ == "__main__":
    sys.exit(main())
