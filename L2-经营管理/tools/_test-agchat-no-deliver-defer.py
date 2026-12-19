#!/usr/bin/env python3
"""自证：`--no-deliver` 必须**跨信道**成立（第 62 笔，实证漏洞）。

病：`--no-deliver` 只作用在同步信道。原实现先写 DIGEST 再判 no_deliver（判在 else 分支里），
    于是"不投"变成"**30 分钟后由 digest 批处理真投出去**"。
实证（TSK-DEL-0441 每 ~30min 一封、连投两天）：夹具运行 nd=1 + 夹具队列，
     正文 src=… BASE=/home/cx/dptest ledger=生产台账 queue=/tmp/ft-sched-*/queue.jsonl nd=1
     三道守卫（夹具拦截 / 影子拦截 / 账投分裂）全因 nd=1 或夹具队列被跳过，
     信照样进了生产信箱 —— 差别只是"晚 30 分钟投"。

阶1   defer + --no-deliver ⇒ 摘要队列**零增长**，state=no_deliver，queued=False
阶2   正控：同一个 to 走 defer、**不带** --no-deliver ⇒ 队列 +1 行（证明判据分得开两种沉默）
阶2b  正控行必须是 receipt_deferred（不是别的形状）
阶3   环境变量 AG_CHAT_NO_DELIVER=1 与 --no-deliver 同效
阶4   非 defer（直接投）+ --no-deliver ⇒ 也不入队（回归：原路径不许被我改坏）
阶4b  非 defer 影子态必须自报 queued=False
阶5   一阶负控：把修复锚点挖掉（去掉 raise _ShadowDeferredSkip）⇒ 阶1 必须**红**（队列 +1）
阶5b  变异体不许污染生产摘要队列（全程 AG_CHAT_DIGEST 隔离在 /tmp）
阶6   修复必须**只**动影子这一处：不带 --no-deliver 的 defer 行为逐字不变（行数 +1、state=deferred）
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time

ROOT = "/home/cx/dptest"
AG = os.path.join(ROOT, "tools", "ag-chat.py")
OK = FAIL = 0
fails = []


def chk(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ " + name + (("  " + str(detail)) if detail != "" else ""))
    else:
        FAIL += 1
        fails.append(name)
        print("  ❌ " + name + (("  " + str(detail)) if detail != "" else ""))


def run(tool, args, digest, extra_env=None):
    e = dict(os.environ)
    e["AG_CHAT_DIGEST"] = digest
    e.pop("AG_CHAT_NO_DELIVER", None)
    e.pop("AG_CHAT_STUB_SEND", None)
    if extra_env:
        e.update(extra_env)
    r = subprocess.run([sys.executable, tool, "send", "--delivery", "defer", *args],
                       capture_output=True, text=True, timeout=180, env=e)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def rows(digest):
    try:
        return [json.loads(l) for l in open(digest, encoding="utf-8") if l.strip()]
    except OSError:
        return []


def body(txt):
    """取最后一行 JSON（ag-chat 会同时打 stderr 噪声），失败返回 {}。"""
    for ln in reversed((txt or "").strip().splitlines()):
        ln = ln.strip()
        if ln.startswith("{") and ln.endswith("}"):
            try:
                return json.loads(ln)
            except ValueError:
                continue
    return {}


TO = "陈方端"          # 别人家的席位：全程 AG_CHAT_DIGEST 隔离 ⇒ 不会真投到他那儿
# ★★ 每次运行换一个不重复的正文后缀：ag-chat 有「60 秒内同会话同文本」去重（code=20），
#   判据件正文写成常量 ⇒ **第二次连跑时第一阶就拿不到 body**（实测：第二次跑 12 阶里 7 阶假红）。
#   口径：**判据件必须能连跑两次**，凡经 ag-chat 造数据的判据，正文必须带 nonce。
_NONCE = "%d-%d" % (os.getpid(), int(time.time()))
with tempfile.TemporaryDirectory(prefix="nd-defer-") as td:
    dg = os.path.join(td, "digest.jsonl")

    # ── 阶1：影子 + defer ⇒ 零增长
    rc, out = run(AG, ["--no-deliver", "--to", TO, "--text", "阶1 影子defer " + _NONCE], dg)
    j = body(out)
    chk("阶1 defer + --no-deliver ⇒ 摘要队列零增长", len(rows(dg)) == 0,
        "队列行数=%d" % len(rows(dg)))
    chk("阶1b 必须自报 state=no_deliver 且 queued=False（不许自称 deferred 排上了）",
        j.get("state") == "no_deliver" and j.get("queued") is False,
        "state=%s queued=%s" % (j.get("state"), j.get("queued")))

    # ── 阶2：正控（不带 --no-deliver）⇒ 队列 +1
    rc, out = run(AG, ["--to", TO, "--text", "阶2 正控defer " + _NONCE], dg)
    j2 = body(out)
    r2 = rows(dg)
    chk("阶2 正控：defer 不带 --no-deliver ⇒ 队列 +1 行（判据要能分开两种沉默）",
        len(r2) == 1, "队列行数=%d state=%s" % (len(r2), j2.get("state")))
    chk("阶2b 正控行必须是 receipt_deferred", bool(r2) and r2[-1].get("type") == "receipt_deferred",
        r2[-1].get("type") if r2 else "-")
    chk("阶2c 正控行必须自报 queued=True（同屏同口径）", j2.get("queued") is True, j2.get("queued"))

    # ── 阶3：环境变量同效
    before = len(rows(dg))
    rc, out = run(AG, ["--to", TO, "--text", "阶3 env 影子 " + _NONCE], dg,
                  extra_env={"AG_CHAT_NO_DELIVER": "1"})
    j3 = body(out)
    chk("阶3 AG_CHAT_NO_DELIVER=1 与 --no-deliver 同效（队列不增、state=no_deliver）",
        len(rows(dg)) == before and j3.get("state") == "no_deliver",
        "队列=%d→%d state=%s" % (before, len(rows(dg)), j3.get("state")))

    # ── 阶4：非 defer 路径（回归）
    before = len(rows(dg))
    rc, out = run(AG, ["--no-defer", "--no-deliver", "--to", TO, "--text", "阶4 直接投影子 " + _NONCE], dg)
    j4 = body(out)
    chk("阶4 直接投（--no-defer）+ --no-deliver ⇒ 队列不增、state=no_deliver（原路径未被改坏）",
        len(rows(dg)) == before and j4.get("state") == "no_deliver",
        "队列=%d→%d state=%s" % (before, len(rows(dg)), j4.get("state")))
    chk("阶4b 直接投的影子态也必须自报 queued=False", j4.get("queued") is False, j4.get("queued"))

    # ── 阶5：一阶负控（只动影子这一处）
    src = open(AG, encoding="utf-8").read()
    anchor = "                raise _ShadowDeferredSkip()      # 影子模式：连摘要队列也不写（见上）"
    chk("阶5 负控锚点在件里唯一（挖不中就不是外科式）", src.count(anchor) == 1, "命中=%d" % src.count(anchor))
    # ★ 变异体必须放在 tools/ 里：ag-chat 会 import 同目录兄弟模块，放 /tmp 会因缺件报错
    #   —— 那种"红"是缺件冒充负控（今晚栽过的形状），不是锚点在判。
    mut = os.path.join(ROOT, "tools", "_mut-ag-chat-nd.py")
    open(mut, "w", encoding="utf-8").write(src.replace(anchor, "                pass  # 挖掉影子跳过"))
    dg2 = os.path.join(td, "digest-mutant.jsonl")
    rc, out = run(mut, ["--no-deliver", "--to", TO, "--text", "阶5 变异体 " + _NONCE], dg2)
    chk("阶5a ★★★变异体上阶1 必须**红**：队列会 +1（=修复前的病）", len(rows(dg2)) == 1,
        "变异体队列行数=%d" % len(rows(dg2)))
    chk("阶5b 变异体不许污染生产摘要队列",
        os.path.getsize(os.path.join(ROOT, "data/dispatch/ag-chat-digest.jsonl")) > 0
        and not any(str(r.get("text","")).startswith("阶5 变异体") for r in rows(os.path.join(ROOT, "data/dispatch/ag-chat-digest.jsonl"))))

    # ── 阶6：修复只动影子这一处
    dg3 = os.path.join(td, "digest-plain.jsonl")
    rc, out = run(mut, ["--to", TO, "--text", "阶6 变异体无影子 " + _NONCE], dg3)
    chk("阶6 不带 --no-deliver 时变异体与真件同行为（defer 照常入队 1 行）",
        len(rows(dg3)) == 1 and body(out).get("state") == "deferred",
        "队列=%d state=%s" % (len(rows(dg3)), body(out).get("state")))

try:
    os.unlink(os.path.join(ROOT, "tools", "_mut-ag-chat-nd.py"))
except OSError:
    pass
print("\n自证：%d/%d 通过" % (OK, OK + FAIL))
sys.exit(0 if FAIL == 0 else 1)
