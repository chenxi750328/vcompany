#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""judge-chat-terminal-states.py —— 判据：ag-chat 的终态集合必须覆盖「本轮已结束」的全部状态

背景（2026-12-02 10:53 陈小九/VP 定位）：
  tools/ag-chat.py L1335
    TERMINAL_STATES = ("replied", "acked_no_reply", "cannot_start", "expired")
  L1380
    open_chats = [r for r in latest().values() if r.get("state") not in TERMINAL_STATES ...]

  `not_acked` 不在该集合 ⇒ 所有 not_acked 的 chat 永远算 open ⇒ 每轮 sweep 重投
  ⇒ 每 30 分钟同一批回执重投一次（陈克劳 12-02 观测：08:00→10:30 序列 [2,2,2,6,10,14]，09:30 起 +4）。

论据修正记录（2026-12-02 11:00）：
  本条判据初版给 acked_running 的理由是「重复投递无损」——**已证伪**。
  ag-chat.py L133 DEDUP_WINDOW_SEC = 60，而 sweep 重投周期 1800s ⇒ 窗口 ≪ 周期
  ⇒ hash 去重一次都不会触发 ⇒ 每次重投都是真实投递（会唤醒对方一轮）。
  改后的理由：「已投达，投递动作已完成」——依据 L536 `acked_running = 新 turn 已开始，尚未结束`。
  ⇒ 判据不得带一条已被证伪的论据运行。

三阶自证（本判据本身必须能证明会红）：
  一阶：坏实现（not_acked 不在终态集合）⇒ 红   ← 现在就是这一阶
  二阶：修好（补进终态集合或拆分状态）⇒ 绿
  三阶：负控 —— 用 --fixture 造一份「not_acked 在终态集合」的桩，须判绿；
        造一份「漏更多状态」的桩，须判红。两步都过才算判据本身有效。

用法：
  python3 tools/judge-chat-terminal-states.py            # 判现网（现在应红）
  python3 tools/judge-chat-terminal-states.py --selftest # 三阶自证
  python3 tools/judge-chat-terminal-states.py --json     # 机读输出

红线：只读 ag-chat.py，不 import 它有副作用的模块，不改任何文件。
"""
import argparse
import ast
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TARGET = os.path.join(ROOT, "tools", "ag-chat.py")

# 「本轮已结束」的状态全集 —— 这个集合由 SPIKE 决定，不由实现决定。
# 判据的核心主张：凡是「这一轮不会再有新结果」的状态，都必须出现在终态集合里。
MUST_BE_TERMINAL = [
    ("replied",         "已回复"),
    ("acked_no_reply",  "接单但没回正文"),
    ("cannot_start",    "起不来"),
    ("expired",         "已过期"),
    # ↓ 这三条是判据的主张，实现里缺的就是它们
    ("not_acked",       "投递了但对方没醒（未产生新 turn）"),
    ("acked_running",   "接单且正在跑 ⇒ 已投达，投递动作已完成；重投不会得到不同结果"),
    ("self_addressed",  "发给自己（不需要投递）"),
]


def read_terminal_states(path):
    """AST 读出 TERMINAL_STATES 的字符串元组。读不到返回 (None, 原因)。"""
    try:
        src = open(path, encoding="utf-8", errors="ignore").read()
    except OSError as e:
        return None, "读不到文件: %s" % e
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        return None, "语法错: %s" % e
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        for tgt in node.targets:
            if isinstance(tgt, ast.Name) and tgt.id == "TERMINAL_STATES":
                v = node.value
                if isinstance(v, (ast.Tuple, ast.List)):
                    out = []
                    for e in v.elts:
                        if isinstance(e, ast.Constant) and isinstance(e.value, str):
                            out.append(e.value)
                    return out, ""
                return None, "TERMINAL_STATES 不是字面量元组/列表（无法静态判定）"
    return None, "没找到 TERMINAL_STATES 赋值"


def parse_open_chats_filter(path):
    """确认 open_chats 的过滤条件确实是 not in TERMINAL_STATES（而不是别的东西）。"""
    src = open(path, encoding="utf-8", errors="ignore").read()
    m = re.search(r'open_chats\s*=\s*\[[^\]]*not\s+in\s+TERMINAL_STATES', src)
    return bool(m), (m.group(0)[:120] if m else "")


def judge(states, used_filter, used_filter_src):
    checked = []
    missing = []
    for st, why in MUST_BE_TERMINAL:
        present = st in (states or [])
        checked.append({"state": st, "in_terminal": present, "why": why})
        if not present:
            missing.append({"state": st, "why": why})
    verdict = "PASS" if (not missing and used_filter) else "FAIL"
    return {
        "verdict": verdict,
        "terminal_states": states,
        "must_be_terminal": [s for s, _ in MUST_BE_TERMINAL],
        "missing": missing,
        "open_chats_uses_terminal_filter": used_filter,
        "open_chats_src": used_filter_src,
        "checked": checked,
    }


def run_check(path=None, json_out=False):
    path = path or TARGET
    states, err = read_terminal_states(path)
    used_filter, src = parse_open_chats_filter(path)
    if states is None:
        res = {"verdict": "FAIL", "error": err, "path": path}
    else:
        res = judge(states, used_filter, src)
        res["path"] = path
    if json_out:
        print(json.dumps(res, ensure_ascii=False))
    else:
        print("判据：ag-chat 终态集合须覆盖「本轮已结束」的全部状态")
        print("  目标文件 : %s" % path)
        print("  现读集合 : %s" % (states,))
        print("  过滤点   : %s %s" % ("✅ 用 not in TERMINAL_STATES" if used_filter else "❌ 未找到",
                                      ("（%s）" % src) if src else ""))
        print()
        if states is None:
            print("  ❌ %s" % err)
        else:
            for c in res["checked"]:
                print("  %s %-16s %s" % ("✅" if c["in_terminal"] else "❌", c["state"], c["why"]))
            print()
            if res["missing"]:
                print("  缺项 %d 个：%s" % (len(res["missing"]), [m["state"] for m in res["missing"]]))
                print("  ⇒ 这些状态永远不被算终态 ⇒ 每轮 sweep 重投")
        print()
        print("RESULT: %s" % res["verdict"])
    return 0 if res["verdict"] == "PASS" else 1


def selftest():
    """三阶自证：一阶坏实现必红 / 二阶修好必绿 / 三阶负控（漏更多）必红。"""
    import tempfile
    d = tempfile.mkdtemp(prefix="judge-term-")
    ok = True

    def mk(name, states):
        p = os.path.join(d, name)
        body = "TERMINAL_STATES = %r\n\n" % (tuple(states),)
        body += 'def f(latest):\n    open_chats = [r for r in latest.values() if r.get("state") not in TERMINAL_STATES]\n    return open_chats\n'
        open(p, "w", encoding="utf-8").write(body)
        return p

    # 一阶：坏实现 = 现网的集合（缺 not_acked 等）⇒ 必须红
    p1 = mk("bad.py", ("replied", "acked_no_reply", "cannot_start", "expired"))
    import io
    from contextlib import redirect_stdout
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc1 = run_check(p1, json_out=True)
    print("[一阶] 坏实现（现网集合）⇒ rc=%d（期望 1）%s" % (rc1, "✅" if rc1 == 1 else "❌ 判据不会红！"))
    ok &= (rc1 == 1)

    # 二阶：修好（全部补齐）⇒ 必须绿
    p2 = mk("good.py", [s for s, _ in MUST_BE_TERMINAL])
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc2 = run_check(p2, json_out=True)
    print("[二阶] 修好（全部补齐）⇒ rc=%d（期望 0）%s" % (rc2, "✅" if rc2 == 0 else "❌"))
    ok &= (rc2 == 0)

    # 三阶负控：漏得更多（只留 replied）⇒ 必须红
    p3 = mk("worse.py", ("replied",))
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc3 = run_check(p3, json_out=True)
    print("[三阶] 负控（只留 replied）⇒ rc=%d（期望 1）%s" % (rc3, "✅ 不静默" if rc3 == 1 else "❌ 静默通过！"))
    ok &= (rc3 == 1)

    print()
    print("SELFTEST: %s" % ("PASS（判据能红能绿且负控不静默）" if ok else "FAIL"))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", default=None, help="目标文件（默认 tools/ag-chat.py）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    return run_check(a.path, a.json)


if __name__ == "__main__":
    sys.exit(main())
