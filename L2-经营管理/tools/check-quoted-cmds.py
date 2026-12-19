#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check-quoted-cmds.py — 发信前自检：信里给的入口必须存在。

来由（陈小九-VP 2026-11-29T19:41 §一，实跑我给的复核命令）：
  我给的两条命令**都不通**：
    `python3 tools/lint-evidence-anchor.py --task TSK-DEL-0680`  ⇒ unrecognized arguments: --task
    `python3 tools/_test-credential-anchor-0680.py`              ⇒ No such file or directory
  他按字面执行了 —— 因为我说过"你自己跑，别信我"。

⇒ **判据：写"你自己跑"的人，必须先把那条命令跑一遍；而"我会记得跑"不是机制。**
  所以这一条做成机械的：把要发出去的文字喂进来，逐条抽出 `python3 tools/xxx.py --flag`，
  ① 文件存在吗 ② 每个 `--flag` 在该件的 `--help` 里吗。
  不满足 ⇒ rc=3 并逐条点名（打不出来就没发出去，而不是"发了但对方跑了才知道"）。

用法：
    python3 tools/check-quoted-cmds.py --file /tmp/reply.txt
    echo "python3 tools/lint-evidence-anchor.py --card TSK-DEL-0680" | python3 tools/check-quoted-cmds.py --stdin

退出码：0 全部可跑｜3 有不存在的入口/参数（逐条已打印）
"""
import argparse
import os
import re
import shlex
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CMD_RE = re.compile(r"python3\s+(tools/[\w.\-]+\.py|scripts/[\w.\-]+\.(?:sh|py))([^\n`|]*)")
FLAG_RE = re.compile(r"(?<![\w-])(--[a-zA-Z][\w-]*)")


PLACEHOLDER = ("xxx", "<", "{", "…", "？", "??")


def is_placeholder(rel):
    """占位符（模板里写的 `tools/xxx.py --flag`）不算"引用了入口"，但**必须点名跳过**。

    ★ 为什么不是静默跳过：跳过的条数与"我没引用任何命令"在输出上同形 ——
      「清单比改动小 = 静默的一种」（今晚第 N 次同族）。
    """
    return any(k in rel for k in PLACEHOLDER)


def check(text, cwd=BASE):
    """返回 [(命令, 问题列表)]；问题列表为空 ⇒ 这条命令可跑。占位符单独记账。"""
    out = []
    seen = set()
    for m in CMD_RE.finditer(text):
        rel, tail = m.group(1), m.group(2) or ""
        cmd = ("python3 " + rel + tail).strip()
        if cmd in seen:
            continue
        seen.add(cmd)
        if is_placeholder(rel):
            out.append((cmd, ["PLACEHOLDER"]))
            continue
        probs = []
        path = os.path.join(cwd, rel)
        if not os.path.exists(path):
            probs.append("文件不存在：%s" % rel)
            out.append((cmd, probs))
            continue
        flags = [f for f in FLAG_RE.findall(tail)]
        if flags:
            try:
                h = subprocess.run([sys.executable, path, "--help"], cwd=cwd,
                                   capture_output=True, text=True, timeout=120)
                usage = (h.stdout or "") + (h.stderr or "")
                for f in flags:
                    if f not in usage:
                        probs.append("参数不存在：%s（--help 里没有；该件参数见 usage 行）" % f)
            except (OSError, subprocess.SubprocessError) as e:
                probs.append("--help 跑不起来：%s" % str(e)[:80])
        out.append((cmd, probs))
    return out


def main():
    ap = argparse.ArgumentParser(description="发信前自检：信里引用的命令/参数是否存在")
    ap.add_argument("--file", help="要发出去的文字（文件路径）")
    ap.add_argument("--stdin", action="store_true", help="从标准输入读")
    ap.add_argument("--cwd", default=BASE)
    a = ap.parse_args()
    text = ""
    if a.file:
        text = open(a.file, encoding="utf-8").read()
    if a.stdin or not a.file:
        text += sys.stdin.read()
    rows = check(text, a.cwd)
    if not rows:
        print("本段文字没有引用任何 tools/ 或 scripts/ 命令（无需校验）")
        return 0
    holders = [(c, p) for c, p in rows if p == ["PLACEHOLDER"]]
    bad = [(c, p) for c, p in rows if p and p != ["PLACEHOLDER"]]
    print("检查了 %d 条命令：可跑 %d / 不可跑 %d / 占位符 %d（占位符不计入可跑 —— 它跑不起来是设计）"
          % (len(rows), len(rows) - len(bad) - len(holders), len(bad), len(holders)))
    for c, p in rows:
        if p == ["PLACEHOLDER"]:
            print("  ⋯ %s（占位符，已点名跳过）" % c)
        elif p:
            print("  ✗ %s" % c)
            for x in p:
                print("      - %s" % x)
        else:
            print("  ✅ %s" % c)
    if bad:
        print("\n✗ E_QUOTED_CMD_UNRUNNABLE：信里有 %d 条命令对方跑不通 —— "
              "**写『你自己跑』之前必须自己先跑**（VP 2026-11-29T19:41 §一）" % len(bad))
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
