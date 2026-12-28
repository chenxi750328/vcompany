#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""judge_stamp.py · 判据读数必须带**执行时刻**与**被读件的 sha**。

★★ 来历（CTO chat-20261204-204953 第二点，今天第 N 次同一个建议）：
```
我 20:48 报：有值 41/41 ｜合规 0/41
CTO 20:50 跑同一件：合规 32/41，9 条"缺 can_red_proof"
⇒ 差在我迁完自己 20 条之后重跑过没有。**判据读数必须带执行时刻**，否则又变成"两人两数"。
```
★ 根因不是"谁算错了"，是**判据报的数没有时间坐标也不绑定输入版本**：
  同一个判据在 20:48 与 20:50 说了两个数，而两次输出长得一模一样 ⇒ 无法判断谁对。

契约（一行，四个键固定，顺序固定）：
    AT=<ISO8601 带时区> SRC=<被读文件相对路径> SHA=<sha256 前12位> MTIME=<ISO>
没有这一行 ⇒ 这个数不可引用（与 judge_io 的 DOMAIN 行并列：一行说"我读了什么"，一行说"什么时候读的"）。

用法：
    from judge_stamp import stamp
    stamp("data/task-registry.jsonl")        # 一行
    stamp(["a.jsonl", "b.json"])             # 多源多行

退出码（供 --selftest）：0 绿 ｜1 红
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _now():
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _sha12(path):
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for c in iter(lambda: f.read(1 << 20), b""):
                h.update(c)
        return h.hexdigest()[:12]
    except Exception:
        return "MISSING"


def _mtime(path):
    try:
        return _dt.datetime.fromtimestamp(os.path.getmtime(path)).astimezone().isoformat(
            timespec="seconds")
    except Exception:
        return "-"


def domain_fp(path):
    """目录域的指纹：sha256(排序后的 relpath:size:mtime_ns)。
    ★ CTO chat-20261204-225842-d29c6f §二 裁 ②：`SHA=N/A（目录）` 是对的——「没算出来」与
      「不适用」不许混成 MISSING。但只写 N/A 会丢掉一件事：**这个域里当时有哪几件**。
      ⇒ 这个指纹回答的是「我读的是不是同一批文件」，而不是「内容有没有变」——
        对目录域来说，这才是 SRC 想问的。
      ★ 不逐文件 sha 再 sha（内容指纹）：**慢判据会被绕过**（同 DP-28）。
    取不到 ⇒ 返回 "UNREADABLE"，不返回 None（None 会被读成「没这一格」）。
    """
    import hashlib
    try:
        rows = []
        for root, dirs, fs in os.walk(path):
            dirs.sort()
            for fn in sorted(fs):
                ap = os.path.join(root, fn)
                try:
                    st = os.stat(ap)
                except OSError:
                    continue
                rows.append("%s:%d:%d" % (
                    os.path.relpath(ap, path).replace(os.sep, "/"), st.st_size, st.st_mtime_ns))
        if not rows:
            return "EMPTY"
        return hashlib.sha256("\n".join(sorted(rows)).encode()).hexdigest()[:16]
    except OSError:
        return "UNREADABLE"


def stamp(path, at=None, tool=None):
    # ★ CTO chat-20261204-235425-6044a4 §一：自动推断出来的凭证，必须声明它的推断范围。
    #   inspect.stack()[1] 取「直接调用者」：经包装函数调用 ⇒ TOOL 指错件（比不打印更坏）。
    #   ⇒ 行尾打 TOOL_SOURCE=direct_caller（推断）/ explicit（调用方显式传 tool= 覆盖）。
    """打印契约行；返回该字符串（便于夹具断言）。路径可相对 ROOT。"""
    p = path if os.path.isabs(path) else os.path.join(ROOT, path)
    rel = os.path.relpath(p, ROOT) if os.path.isabs(path) else path
    # ★★★ CTO chat-20261204-224447-b66933 §四：报数行必须带**两样**——
    #   ①被读件的 sha/mtime（**输入**）②制造该数的件 sha（**工具**）。
    #   不带 HEAD：HEAD 是"库的状态"，会因**无关提交**而变 ⇒ "数没变、HEAD 变了"被读成
    #   "数可能变了"，那是另一种噪声。要回答"哪个版本"，问的是这两个，不是整库版本。
    #   TOOL= 取调用栈上一层的文件名 ⇒ 每件自动带上自己的版本，不用改 30 个消费者。
    if tool:
        _tool, _tsource = tool, "explicit"   # 调用方显式声明（可覆盖 inspect 推断）
    else:
        _tool = "-"
        try:
            import inspect
            _f = inspect.stack()[1].filename
            if os.path.isfile(_f):
                _tr = os.path.relpath(_f, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
                _tool = "%s@%s" % (_tr, _sha12(_f))
        except Exception:
            _tool = "-"   # 取不到就明写 -，不许编一个
        _tsource = "direct_caller" if _tool != "-" else "unresolved"
    # ★ CTO chat-20261204-225842 §二：目录域 ⇒ **SHA=N/A（不是 MISSING）** + `DOMAIN_FP=`
    #   「没算出来」(MISSING) 与「不适用」(N/A) 是两回事，不许混；
    #   而 DOMAIN_FP 回答的是「我读的是不是同一批文件」，正是目录域 SRC 想问的。
    if os.path.isdir(os.path.expanduser(p)):
        sha_col = "N/A（目录：无单一内容哈希，改用 DOMAIN_FP）"
        fp = domain_fp(os.path.expanduser(p))
    else:
        sha_col = _sha12(p)
        fp = ""
    line = "AT=%s SRC=%s SHA=%s MTIME=%s TOOL=%s TOOL_SOURCE=%s%s" % (
        at or _now(), rel, sha_col, _mtime(p), _tool, _tsource,
        (" DOMAIN_FP=%s" % fp) if fp else "")
    print(line)
    return line


def stamp_many(paths, at=None):
    at = at or _now()
    return [stamp(p, at=at) for p in paths]


def _st():
    import tempfile
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    t = tempfile.mkdtemp(prefix="stamp-")
    f = os.path.join(t, "a.jsonl")
    open(f, "w").write("{}\n")
    line = stamp(f)
    rep("阶1 契约行四个键齐（AT/SRC/SHA/MTIME）",
        all(k in line for k in ("AT=", "SRC=", "SHA=", "MTIME=")), line[:40])
    # 阶2 ★ 内容变 ⇒ SHA 必须变（否则这个 sha 证明不了版本）
    l1 = stamp(f)
    open(f, "a").write("{}\n")
    l2 = stamp(f)
    rep("阶2 ★内容变了 ⇒ SHA 必须变（不变就等于没绑定版本）",
        l1.split("SHA=")[1].split()[0] != l2.split("SHA=")[1].split()[0],
        "%s → %s" % (l1.split("SHA=")[1].split()[0], l2.split("SHA=")[1].split()[0]))
    # 阶3 文件不存在 ⇒ 必须写 MISSING，不许静默成功
    l3 = stamp(os.path.join(t, "__no__.x"))
    rep("阶3 文件不存在 ⇒ SHA=MISSING（不许静默当没事）", "SHA=MISSING" in l3, "MISSING")
    # 阶4 ★ AT 必须带时区（否则"20:48"在哪个时区都不知道）
    l4 = stamp(f)
    atv = l4.split("AT=")[1].split()[0]
    rep("阶4 ★AT 必须带时区偏移（裸时刻无法跨机比较）",
        ("+" in atv[10:] or atv.endswith("Z")), atv)
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


if __name__ == "__main__":
    sys.exit(_st() if "--selftest" in sys.argv else (stamp(sys.argv[1]) and 0))
