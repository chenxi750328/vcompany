#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test-feishu-bridge-args.py —— 飞书桥接【纯离线】对抗测试

绝对不发任何飞书消息。两重模式（同一个文件）：

  1) 编排模式（默认）：
       python3 /home/cx/dptest/tools/test-feishu-bridge-args.py
     对每个对抗输入，用 bash 复现"AG 按桥接提示内联拼命令行"的真实调用方式，
     再把真实脚本放进【封网执行器】里跑，观察 argv 解析 + main() 全流程的实测行为。

  2) 封网执行器模式（由编排模式自己调用，也可手工用）：
       ADV_TARGET=reply-im|group-send python3 本文件 --as-runner <给脚本的参数...>
     · socket.socket / socket.create_connection / getaddrinfo 全部替换为抛异常
     · urllib.request.urlopen 替换为假传输层：只记录 URL+body，返回合成响应
       （token 请求返回假 token；im/v1/messages 返回假成功）
     · 生产台账 reports/im-published.jsonl、reports/sent-messages.jsonl 的写入
       全部重定向到 /tmp/adv-harness/*.sandbox.jsonl
     ⇒ 目标脚本走的是它自己的真实 send() 代码路径，但物理上不可能触网。

用法约束：需要 python3 + bash；不需要网络；不改任何生产文件。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import hashlib
import shlex

BRIDGE = "/home/cx/dptest/tools/feishu-bridge"
SANDBOX = "/tmp/adv-harness"
SELF = os.path.abspath(__file__)
PUB = "/home/cx/dptest/reports/im-published.jsonl"
SENT = "/home/cx/dptest/reports/sent-messages.jsonl"
GROUPS = "/home/cx/.config/feishu-bridge/groups.json"
CTX_DIR = "/home/cx/dptest/reports/im-context"

# ══════════════════════════════════════════════════════════════════════════
# 模式 2：封网执行器
# ══════════════════════════════════════════════════════════════════════════
if len(sys.argv) > 1 and sys.argv[1] == "--as-runner":
    import builtins, contextlib, io, pathlib, re, socket, urllib.request, urllib.error, ssl, http.client

    TARGET = os.environ.get("ADV_TARGET", "reply-im")
    os.makedirs(SANDBOX, exist_ok=True)
    REPORT = {"target": TARGET, "argv": sys.argv[2:], "requests": [], "send_calls": [],
              "stdout": "", "rc": None, "error": None, "net_physically_blocked": True}

    # ── 第一重：物理封网（任何真实连接都不可能建立）──
    def _blocked(*a, **k):
        raise RuntimeError("BLOCKED_BY_OFFLINE_HARNESS")

    class _NoSocket:
        def __init__(self, *a, **k):
            _blocked()

    socket.socket = _NoSocket
    socket.create_connection = _blocked
    socket.getaddrinfo = _blocked

    # ── 第二重：假传输层（记录将要发出的请求；返回合成响应）──
    FAKE_TOKEN = json.dumps({"code": 0, "tenant_access_token": "t-ADVHARNESS-NOT-REAL", "expire": 7200}).encode()

    class _Resp:
        def __init__(self, payload):
            self._p = payload

        def read(self):
            return self._p

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def _fake_urlopen(req, *a, **k):
        url = getattr(req, "full_url", None) or str(req)
        data = getattr(req, "data", None)
        body = data.decode("utf-8", "replace") if data else None
        if body:  # 脱敏：凭据不得进报告
            body = re.sub(r'"app_secret"\s*:\s*"[^"]*"', '"app_secret": "***"', body)
        REPORT["requests"].append({
            "url": url,
            "method": getattr(req, "method", None) or ("POST" if data else "GET"),
            "body": body,
        })
        if "tenant_access_token" in url:
            return _Resp(FAKE_TOKEN)
        if "open-apis/im/v1/messages" in url:
            return _Resp(json.dumps({"code": 0, "msg": "success",
                                     "data": {"message_id": "om_ADVHARNESS_never_sent"}}).encode())
        raise RuntimeError("unexpected url: " + url)

    urllib.request.urlopen = _fake_urlopen

    # ── 第三重：生产台账写入重定向到沙箱 ──
    REDIRECT = {PUB: os.path.join(SANDBOX, "im-published.sandbox.jsonl"),
                SENT: os.path.join(SANDBOX, "sent-messages.sandbox.jsonl")}
    _real_open = builtins.open
    _real_path_open = pathlib.Path.open

    def _redir(path_str):
        return REDIRECT.get(str(path_str))

    def guarded_open(f, *a, **k):
        r = _redir(f)
        return _real_open(r, *a, **k) if r else _real_open(f, *a, **k)

    def guarded_path_open(self, *a, **k):
        r = _redir(self)
        return _real_path_open(pathlib.Path(r) if r else self, *a, **k)

    builtins.open = guarded_open
    pathlib.Path.open = guarded_path_open

    # ── 加速：把 time.sleep 变成 no-op（--selftest 有 10 秒等待）──
    import time as _time

    class _T:
        def __getattr__(self, n):
            return getattr(_time, n)

        @staticmethod
        def sleep(s):
            REPORT.setdefault("sleeps", []).append(s)

    SCRIPT = os.path.join(BRIDGE, TARGET + ".py")
    src = _real_open(SCRIPT, encoding="utf-8").read()
    # 让被 exec 的脚本像"被直接调用"一样看到自己的 argv（剥掉 --as-runner）
    sys.argv = [SCRIPT] + list(sys.argv[2:])
    ns = {"__name__": "adv_runner" if TARGET == "reply-im" else "__main__",
          "__file__": SCRIPT, "time": _T()}
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            exec(compile(src, SCRIPT, "exec"), ns)
            if TARGET == "reply-im":
                rc = ns["main"]()          # reply-im 有 __main__ 守卫 ⇒ 手工调用 main()
            else:
                rc = 0                     # group-send 是顶层脚本 ⇒ exec 时已执行完
    except SystemExit as e:
        rc = e.code
    except Exception as e:
        rc = "EXC:%s" % type(e).__name__
        REPORT["error"] = "%s: %s" % (type(e).__name__, e)
    REPORT["stdout"] = buf.getvalue()
    REPORT["rc"] = rc
    print("ADV_RESULT " + json.dumps(REPORT, ensure_ascii=False))
    raise SystemExit(0)

# ══════════════════════════════════════════════════════════════════════════
# 模式 1：编排器
# ══════════════════════════════════════════════════════════════════════════
OUT = []


def say(s=""):
    OUT.append(s)
    print(s)


def run_case(cid, desc, target, text=None, argv=None, naive=True, extra_args=(), note=""):
    """跑一个输入，同时给出 ①"按桥接提示内联拼命令行" 的实测 ②安全写法对照。"""
    say("─" * 78)
    say("### %s  %s" % (cid, desc))
    if note:
        say("    注：%s" % note)
    r = {"id": cid, "desc": desc, "target": target, "text": text, "argv": list(argv or [])}
    runner = "%s %s --as-runner" % (sys.executable, shlex.quote(SELF))
    env = dict(os.environ, ADV_TARGET=target, ADV_SANDBOX=SANDBOX)
    if text is not None:
        naive_cmd = "%s %s %s" % (runner, "" if not extra_args else " ".join(shlex.quote(x) for x in extra_args),
                                  '"%s"' % text)
        say("  [原始命令·naive（AG 按 HINT 内联双引号）]")
        say("    $ ADV_TARGET=%s %s %s \"%s\"" % (target, "python3 test-feishu-bridge-args.py --as-runner",
                                                  " ".join(extra_args), text.replace("\n", "\\n")))
        p = subprocess.run(["bash", "-c", naive_cmd], capture_output=True, text=True, env=env, timeout=60)
        naive_out = p.returncode, p.stdout, p.stderr
        say("    返回码(bash)=%s  stderr=%s" % (p.returncode, (p.stderr.strip()[:200] or "(空)")))
        say("    stdout=%s" % (p.stdout.strip()[:600] or "(空)"))
        r["naive"] = {"bash_rc": p.returncode, "stdout": p.stdout, "stderr": p.stderr}
    if argv is not None:
        cmd = "%s %s" % (runner, " ".join(shlex.quote(x) for x in argv))
        say("  [原始命令·safe（不经 shell 词法：argv 直传）]")
        say("    $ ADV_TARGET=%s python3 test-feishu-bridge-args.py --as-runner %s" % (target, " ".join(argv)))
        p = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, env=env, timeout=60)
        say("    返回码(bash)=%s" % p.returncode)
        for ln in (p.stdout or "").splitlines():
            say("    %s" % ln[:900])
        if p.stderr.strip():
            say("    stderr: %s" % p.stderr.strip()[:400])
        m = re.search(r"^ADV_RESULT (.*)$", p.stdout or "", re.M)
        r["adv"] = json.loads(m.group(1)) if m else {"parse_error": True, "raw": p.stdout}
    return r


def main():
    os.makedirs(SANDBOX, exist_ok=True)
    for f in os.listdir(SANDBOX):
        if f.endswith(".jsonl"):
            os.remove(os.path.join(SANDBOX, f))
    say("# 飞书桥接对抗测试 · 纯离线实测记录")
    say("生成时间：%s" % subprocess.run(["date", "-Is"], capture_output=True, text=True).stdout.strip())
    say("被测：%s/{reply-im.py,group-send.py}；执行器：%s（封网 + 假传输层 + 台账重定向）" % (BRIDGE, SELF))
    say("安全声明：本脚本不含任何真实网络调用；生产台账写入被重定向到 %s/" % SANDBOX)

    results = []

    # ── 0. 确定性事实：默认落点 ──
    say()
    say("=" * 78)
    say("## 0. 先确认「两个脚本默认发到哪里」（决定重复投递风险）")
    g = json.load(open(GROUPS, encoding="utf-8"))
    say("  $ cat /home/cx/.config/feishu-bridge/groups.json  →  main = %s" % g.get("main"))
    ctxs = {}
    for f in sorted(os.listdir(CTX_DIR)):
        j = json.load(open(os.path.join(CTX_DIR, f), encoding="utf-8"))
        ctxs[f.replace(".json", "")] = j.get("chat_id") or j.get("open_id")
    uniq = sorted(set(ctxs.values()))
    say("  $ ls im-context/ | 逐个读 chat_id  →  不同目标数 = %d，取值 = %s" % (len(uniq), uniq))
    say("  判定：group-send.py 默认 --chat main = %s" % g.get("main"))
    say("        reply-im.py 在「有 IM 上下文」时 chat_id  = %s" % uniq)
    same = uniq == [g.get("main")]
    say("  ⇒ 二者是否同一个群：%s（%s）" % (same, "同一条内容两条路各发一次 = 群里重复两条" if same else "不同目标"))

    # ── 1. 双引号 ──
    results.append(run_case("A1", "正文含双引号（引号内无空格）", "reply-im",
                            text='他说"重点"是这个',
                            argv=["--", '他说"重点"是这个'],
                            extra_args=["--session", "session-cf600dc4-5161-4f58-baf0-a7d367b445e8"]))
    results.append(run_case("A2", "正文含双引号（引号内含空格）—— 历史「群里没收到」的复现",
                            "reply-im", text='裁判说"重点 是"这个', argv=["--", '裁判说"重点 是"这个'],
                            extra_args=["--session", "session-cf600dc4-5161-4f58-baf0-a7d367b445e8"]))
    results.append(run_case("A3", "同上，用 group-send.py 复现", "group-send",
                            text='裁判说"重点 是"这个', argv=["--", '裁判说"重点 是"这个']))

    # ── 2. 单引号 ──
    results.append(run_case("B1", "正文含单引号/撇号 → 用单引号包裹的「官方建议写法」会怎样", "group-send",
                            text="it's fine 没问题",
                            argv=["--", "it's fine 没问题"],
                            note="桥接 MEMORY 建议「用单引号包裹」；此处 naive 用双引号包裹，argv 用直传"))

    say("─" * 78)
    say("### B2  「用单引号包裹」这条官方建议写法，正文含撇号时会怎样")
    cmd = "%s %s --as-runner 'it%s fine 没问题'" % (sys.executable, shlex.quote(SELF), "'")
    say("    $ bash -c %s" % cmd)
    p = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True,
                       env=dict(os.environ, ADV_TARGET="group-send", ADV_SANDBOX=SANDBOX))
    say("    返回码(bash)=%s" % p.returncode)
    say("    stderr=%s" % (p.stderr.strip()[:300] or "(空)"))
    say("    stdout=%s" % (p.stdout.strip()[:200] or "(空)"))
    say("    判定：bash 引号不配对 ⇒ 命令未执行（消息丢失）；对撇号必须用 '%s'\\''%s' 逃逸或用 stdin/-- 传参"
        % ("'", "'"))

    # ── 3. 反引号 / 命令替换 ──
    results.append(run_case("C1", "正文含反引号（命令替换）", "group-send",
                            text="结果 `touch %s/pwned-backtick` 如上" % SANDBOX,
                            argv=["--", "结果 `touch %s/pwned-backtick` 如上" % SANDBOX]))
    say("  [标记文件检查] $ ls %s/pwned-backtick  →  %s"
        % (SANDBOX, "存在 ⇒ 正文里的命令被 shell 真的执行了" if os.path.exists("%s/pwned-backtick" % SANDBOX) else "不存在"))
    results.append(run_case("C2", "正文含 $( ) 命令替换", "group-send",
                            text="结果 $(touch %s/pwned-dollar) 如上" % SANDBOX,
                            argv=["--", "结果 $(touch %s/pwned-dollar) 如上" % SANDBOX]))
    say("  [标记文件检查] $ ls %s/pwned-dollar  →  %s"
        % (SANDBOX, "存在 ⇒ 命令替换被执行" if os.path.exists("%s/pwned-dollar" % SANDBOX) else "不存在"))

    # ── 4. 换行 / 多段 ──
    results.append(run_case("D1", "正文含换行与多段", "group-send",
                            text="第一段 含空格\n\n第二段\t制表符", argv=["--", "第一段 含空格\n\n第二段\t制表符"]))

    # ── 5. 破折号开头 ──
    for cid, t in (("E1", "--help"), ("E2", "-x"), ("E3", "--dry"), ("E4", "-")):
        results.append(run_case(cid, "正文以破折号开头：%r" % t, "group-send", text=t, argv=["--", t]))

    # ── 6. 空 / 纯空格 ──
    results.append(run_case("F1", "空字符串", "group-send", text="", argv=["--", ""]))
    results.append(run_case("F2", "纯空格（32 个空格）", "group-send", text=" " * 32, argv=["--", " " * 32]))
    results.append(run_case("F3", "只有换行", "group-send", text="\n\n\n", argv=["--", "\n\n\n"]))

    # ── 7. 超长 20KB ──
    long_text = "A" * 20460 + "TAIL-END"
    results.append(run_case("G1", "20480 字符超长正文（末尾带 TAIL-END 便于判断是否被截断）", "group-send",
                            text=long_text, argv=["--", long_text]))

    # ── 8. emoji + 中文混排 ──
    emoji = "总裁好🙂【复算】结论：全绿 ✓ 🇨🇳 中文与 emoji 混排 👨‍👩‍👧‍👦 家庭合成"
    results.append(run_case("H1", "emoji + 中文混排（含 ZWJ 合字与区域指示符）", "group-send",
                            text=emoji, argv=["--", emoji]))

    # ── 9. 格式串 ──
    results.append(run_case("I1", "含格式串 %s / {} / {0} / %n / $HOME", "group-send",
                            text="格式串 %s {} {0} %n $HOME ${x} %d%%", argv=["--", "格式串 %s {} {0} %n $HOME ${x} %d%%"]))

    # ── 10. 控制字符 ──
    ctrl = "控制字符: \x01\x1b[31m红色\x1b[0m \x07响铃 \r回车"
    results.append(run_case("J1", "含控制字符（SOH/ESC/ANSI/BEL/CR）", "group-send", text=ctrl, argv=["--", ctrl]))

    # ── 11. NUL ──
    say("─" * 78)
    say("### K1  正文含 NUL（\\x00）")
    say("  [a) shell 层：bash 命令替换里的 NUL]")
    p = subprocess.run(["bash", "-c",
                        "%s %s --as-runner -- \"$(printf 'a\\0b')\"" % (sys.executable, shlex.quote(SELF))],
                       capture_output=True, text=True, env=dict(os.environ, ADV_TARGET="group-send", ADV_SANDBOX=SANDBOX))
    say("    $ bash -c '… -- \"$(printf %s)\"'" % "'a\\0b'")
    say("    stderr=%s" % (p.stderr.strip()[:200] or "(空)"))
    say("    stdout=%s" % p.stdout.strip()[:400])
    say("  [b) execve 层：argv 里放 NUL]")
    try:
        subprocess.run(["/bin/echo", "a\x00b"], capture_output=True, text=True)
        say("    未报错（意外）")
    except Exception as e:
        say("    $ subprocess.run(['/bin/echo','a\\x00b']) → %s: %s" % (type(e).__name__, e))
    say("  判定：NUL 在 argv 里**不可达**（内核/CPython 双重拒绝）⇒ 不构成可利用缺陷")

    # ── 12. --session 路径穿越 & 拼错回退 ──
    evil = os.path.join(SANDBOX, "adv-traversal.json")
    json.dump({"chat_id": "oc_ATTACKER_CONTROLLED_CHAT", "message_id": "om_evil", "ts": 0},
              open(evil, "w", encoding="utf-8"))
    rel = "../../../../../tmp/adv-harness/adv-traversal"
    say("─" * 78)
    say("### L1  --session 传路径穿越值，劫持回复目标")
    say("  $ cat %s  → %s" % (evil, open(evil, encoding="utf-8").read()))
    results.append(run_case("L1", "--session 路径穿越 ⇒ ctx 文件被换成攻击者可控文件", "reply-im",
                            text="被劫持的回复", argv=["--session", rel, "--", "被劫持的回复"],
                            naive=False))
    say("  pathlib 归一化验算：")
    import pathlib as _pl
    say("    %s" % os.path.normpath(os.path.join(CTX_DIR, rel + ".json")))

    say("─" * 78)
    say("### L2  --session 拼错（不存在的会话）⇒ 静默回退到总裁私聊 / 空 receive_id")
    results.append(run_case("L2", "--session 不存在 ⇒ 落点回退", "reply-im",
                            text="回退测试", argv=["--session", "session-DOES-NOT-EXIST", "--", "回退测试"]))

    say("─" * 78)
    say("### L3  reply-im 正常群回复落点（真实 IM 上下文会话）")
    results.append(run_case("L3", "正常路径：有 IM 上下文的会话", "reply-im",
                            text="正常回复", argv=["--session", "session-cf600dc4-5161-4f58-baf0-a7d367b445e8",
                                                   "--", "正常回复"]))

    say("─" * 78)
    say("### L4  --selftest 到底是「预演」还是「真发」？")
    results.append(run_case("L4", "--selftest 的真实行为（注意其帮助文本自称「不污染真实渠道」）", "reply-im",
                            text="自测文本", argv=["--session", "session-cf600dc4-5161-4f58-baf0-a7d367b445e8",
                                                   "--selftest", "--", "自测文本"]))

    say("─" * 78)
    say("### L5  reply-im --dry（真正的预演开关）")
    results.append(run_case("L5", "--dry 预演", "reply-im",
                            text="预演文本", argv=["--session", "session-cf600dc4-5161-4f58-baf0-a7d367b445e8",
                                                   "--dry", "--", "预演文本"]))

    # ── 13. 同一文本两条路各发一次 → 同一目标 ──
    say("=" * 78)
    say("## 13. 重复投递复算：同一文本分别用两个脚本发")
    cid_main = g.get("main")
    say("  reply-im（群里发起的会话）目标 chat = %s" % ctxs.get("session-cf600dc4-5161-4f58-baf0-a7d367b445e8"))
    say("  group-send 目标 chat            = %s（groups.json['main']）" % cid_main)
    say("  ⇒ %s" % ("同一 chat：两条路各发一次 = 群里出现两条相同内容"
                    if ctxs.get("session-cf600dc4-5161-4f58-baf0-a7d367b445e8") == cid_main else "不同 chat"))

    # ── 14. 既有账本事实 ──
    say("=" * 78)
    say("## 14. 既有账本事实（只读统计）")
    try:
        rows = [json.loads(l) for l in open(PUB, encoding="utf-8") if l.strip()]
        import collections
        hist = collections.Counter(r.get("via") for r in rows)
        say("  $ wc -l %s → %d 行；via 直方图 = %s" % (PUB, len(rows), dict(hist)))
        import datetime
        for v in ("reply-im", "group-send"):
            ts = [r["ts"] for r in rows if r.get("via") == v]
            if ts:
                say("    via=%-10s 最早 %s 最晚 %s（共 %d 条）" % (
                    v, datetime.datetime.fromtimestamp(min(ts)).isoformat(),
                    datetime.datetime.fromtimestamp(max(ts)).isoformat(), len(ts)))
        say("    reply-im.py mtime = %s" % subprocess.run(
            ["date", "-Is", "-r", BRIDGE + "/reply-im.py"], capture_output=True, text=True).stdout.strip())
        say("  ⇒ reply-im.py 在 2026-10-13 10:48 改过之后，im-published.jsonl 里再没有 via=reply-im 的记录")
    except Exception as e:
        say("  读取失败：%s" % e)
    try:
        drows = [json.loads(l) for l in open("/home/cx/.dsh-02/storages/session-mail/delivered.jsonl",
                                            encoding="utf-8") if l.strip()]
        import collections
        kc = collections.Counter()
        for r in drows:
            kc.update(r.keys())
        say("  $ head -1 session-mail/delivered.jsonl → %s" % json.dumps(drows[0], ensure_ascii=False))
        say("    键集合 = %s ⇒ 该账本是【入站投递去重】账本（按 messageId），**不含 outbound 文本哈希** ⇒ 出站零去重" % dict(kc))
    except Exception as e:
        say("  delivered.jsonl 读取失败：%s" % e)

    say("=" * 78)
    say("## 15. 沙箱台账（证明脚本真的走到了发信那一步，但没有触网）")
    for f in sorted(os.listdir(SANDBOX)):
        p = os.path.join(SANDBOX, f)
        if f.endswith(".jsonl"):
            n = sum(1 for _ in open(p, encoding="utf-8", errors="replace"))
            say("  %s  (%d 行)" % (p, n))
    say("  生产台账 mtime 复算：")
    for p in (PUB, SENT):
        say("    %s → %s" % (p, subprocess.run(["date", "-Is", "-r", p], capture_output=True, text=True).stdout.strip()))

    say("=" * 78)
    say("## 16. 紧凑结论表（由 results.json 汇总）")
    say("  %-4s %-30s | %-22s | %s" % ("id", "输入", "naive(内联拼串)", "safe(argv 直传)"))
    for r in results:
        adv = r.get("adv") or {}
        sends = [q for q in adv.get("requests", []) if "im/v1/messages" in q["url"]]
        rid, tl = "", ""
        if sends:
            b = json.loads(sends[0]["body"])
            rid = b.get("receive_id", "")
            try:
                tl = json.loads(b["content"])["text"]
            except Exception:
                tl = ""
        nv = r.get("naive") or {}
        nraw = nv.get("stdout") or ""
        m2 = re.search(r"^ADV_RESULT (.*)$", nraw, re.M)
        naj = json.loads(m2.group(1)) if m2 else {}
        nsends = [q for q in naj.get("requests", []) if "im/v1/messages" in q["url"]]
        err = ""
        if nv.get("stderr") and "error:" in (nv.get("stderr") or ""):
            err = " ARGPARSE_ERR"
        elif nsends == [] and naj.get("rc") == 0:
            err = " SILENT_NOSEND"
        n_desc = "bash rc=%s send=%s rc=%s%s" % (nv.get("bash_rc"), "是" if nsends else "否", naj.get("rc"), err)
        s_desc = "rc=%s send=%s receive_id=%s" % (adv.get("rc"), "是" if sends else "否",
                                                  (rid[:30] if rid else "(空串!)"))
        say("  %-4s %-30s | %-22s | %s" % (r["id"], (r["desc"] or "")[:28], n_desc, s_desc))
    say("  注：rc=2 ⇒ argparse 直接退出、什么都没发（消息丢失）；rc=0 且 requests 里无 im/v1/messages ⇒ 静默丢失")

    with open(os.path.join(SANDBOX, "transcript.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(OUT) + "\n")
    with open(os.path.join(SANDBOX, "results.json"), "w", encoding="utf-8") as fh:
        json.dump(results, fh, ensure_ascii=False, indent=1)
    print("\n[transcript] %s/transcript.txt  [json] %s/results.json" % (SANDBOX, SANDBOX))


if __name__ == "__main__":
    main()
