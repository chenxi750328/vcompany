#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：**空正文不许发**（rc=64 / E_EMPTY_TEXT），且守卫在投递**之前**。

现场（陈方瑟 2026-11-29T04:24 那封）：`data/dispatch/chats.jsonl` 的 `chat-20261129-042410-f8e2bc`
连四行 `text: ''`，只有 `sent_head`（横幅）⇒ 对方为**一个空正文**开了一整轮 turn：token 花了，正文是零。
「投递成功」证明的是"横幅到了"，不是"发出了一句话"。

一阶 空 / 纯空白 ⇒ rc=64 且 E_EMPTY_TEXT，且**没有任何一次带 --text 的投递**
二阶 文案点明代价（唤醒一轮 turn / 只有横幅），不是只说"非法参数"
三阶 变异：去掉 strip()（纯空白放行）⇒ 必须出现带 --text 的投递（否则一阶不是恒真）

★ 本件踩过两次自己的坑，都留着：
  ① 第一版让变异体**真投递** ⇒ 我给她发了一封空正文（`chat-20261129-120925-1c3f59`）：
     **判据件有副作用 = 用一次真实事故去证明一条判据**。现在全程 `AG_CHAT_SEAT_SEND` 假投递器。
  ② 第二版断言"假投递器未被调用"⇒ 必红，因为 `resolve()` 也调 seat-send（`--resolve`）：
     **断言指错了路，红因与被断言的东西无关**。现在只数"带 --text 的调用"。
"""

# ★ TSK-DEL-0864 P1：`--help` 必须只打印用法，**不得执行主流程、不得写盘**
#   （本件原先只认自己的开关，`--help` 等同"无开关"⇒ 会直接跑主流程并覆盖工作树未提交件）
#   ★ 用惰性 import：守卫插在 docstring 之后时，本件的 `import sys` 可能还在它下面 ⇒ 不能直接引用名字。
if ("--help" in __import__("sys").argv[1:]) or ("-h" in __import__("sys").argv[1:]):
    print("用法：见本件头部 docstring；`--help` 只打印这一行（TSK-DEL-0864：--help 无副作用）")
    __import__("sys").exit(0)
import os; os.environ.setdefault("AG_CHAT_DELIVERY", "direct")
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "tools", "ag-chat.py")
FAKE = os.path.join(ROOT, "tools", "_fake-seat-send-tmp.py")
MARK = os.path.join(ROOT, "tools", "_fake-seat-send-called-tmp")
OK, NG = [], []

FAKE_SRC = (
    "import os, sys, json\n"
    "with open(os.environ['AG_CHAT_MARK'], 'a') as f:\n"
    "    f.write(json.dumps(sys.argv[1:], ensure_ascii=False) + '\\n')\n"
    "if '--resolve' in sys.argv:\n"
    "    print(json.dumps({'ok': True, 'session': 'session-fake', 'name': 'chenfangse'}))\n"
    "else:\n"
    "    print(json.dumps({'ok': True, 'code': 0, 'session': 'session-fake', 'turn': 1}))\n"
)


def ck(n, c, d=""):
    (OK if c else NG).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← " + repr(d)) if d != "" else ""))


def run(src, text, mark):
    env = dict(os.environ, AG_CHAT_SEAT_SEND=FAKE, AG_CHAT_MARK=mark)
    r = subprocess.run([sys.executable, src, "send", "--to", "chenfangse", "--text", text],
                       capture_output=True, text=True, timeout=120, env=env)
    return r.returncode, ((r.stdout or "") + (r.stderr or ""))


def calls(mark):
    if not os.path.exists(mark):
        return []
    with open(mark, encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]


def delivered(mark):
    return [c for c in calls(mark) if "--text" in c]


def main():
    with open(FAKE, "w", encoding="utf-8") as f:
        f.write(FAKE_SRC)
    tmp = [FAKE, MARK + "-1", MARK + "-2"]
    try:
        print("一阶 空正文被拒（三种空）")
        for t in ("", "   ", "\n\t "):
            mark = MARK + "-1"
            if os.path.exists(mark):
                os.unlink(mark)
            rc, out = run(SRC, t, mark)
            ck("正文 %r ⇒ rc=64 且 E_EMPTY_TEXT" % t, rc == 64 and "E_EMPTY_TEXT" in out, (rc, out[:90]))
            ck("  且无任何带 --text 的投递（resolve 允许：它不送达正文）", not delivered(mark), calls(mark)[:2])

        print("\n二阶 文案点明代价（一轮 turn / 只有横幅）")
        src = open(SRC, encoding="utf-8").read()
        i = src.find("E_EMPTY_TEXT")
        ck("文案含 turn 与横幅语义", "turn" in src[i:i + 700] and "横幅" in src[i:i + 700], src[i:i + 100])

        print("\n三阶 变异：去掉 strip() ⇒ 必须出现带 --text 的投递")
        mutant = src.replace('if not (a.text or "").strip():', 'if not (a.text or ""):')
        ck("变异落在被断言的那条路上", mutant != src, "替换未生效 ⇒ 本题无效")
        mp = os.path.join(ROOT, "tools", "_mutant-emptytext-tmp.py")
        mark2 = MARK + "-2"
        if os.path.exists(mark2):
            os.unlink(mark2)
        try:
            with open(mp, "w", encoding="utf-8") as f:
                f.write(mutant)
            rc, out = run(mp, "   ", mark2)
            ck("变异体不拦纯空白（rc≠64）", rc != 64, (rc, out[:90]))
            ck("变异体确实走到投递（出现带 --text 的调用）", bool(delivered(mark2)), calls(mark2)[:2])
        finally:
            tmp.append(mp)
        print("\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
        return 0 if not NG else 1
    finally:
        for f in tmp:
            if os.path.exists(f):
                os.unlink(f)


if __name__ == "__main__":
    sys.exit(main())
