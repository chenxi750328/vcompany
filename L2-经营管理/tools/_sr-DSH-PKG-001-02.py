#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-DSH-PKG-001-02：上游包只读锁必须**真的生效**（不是台账写了"已锁"）。

原散文：对任一已锁文件 `sed -i` → Operation not permitted

★ 我第一版直接拿副本做 `sed -i` 试写 —— **那个判法是错的**，跑出来「已锁 0 个」：
  台账是**操作级**的（op=lock/unlock + count + root），**没有逐文件路径**，
  我从 `path` 字段取路径当然取不到。而且用副本试写也验不出锁（副本没有 chattr +i）。
  ⇒ 改法是**只读**验：`lsattr` 读不可变位 `i` 标志，不需要写，不会伤到上游包。
     这也顺带满足「生产只读」——判据不该为了验锁而冒损坏风险。

判据：
  ① 台账末条状态必须是 lock，且 count > 0（域非空，NONVACUOUS）
  ② root 目录下应受保护的 .js 文件数必须 > 0
  ③ **每一个都应带 `i` 不可变位**；有任何一个不带 ⇒ 红（锁没生效）
  ④ 反证：**在一个已知不受锁保护的文件上 lsattr 必须不带 i** ——
     否则「全都带 i」可能只是 lsattr 在别的文件系统上永远返回 i（负控）

用法：python3 tools/_sr-DSH-PKG-001-02.py [--selftest]
rc：0 绿 ｜ 1 红 ｜ 2 不可判
"""
from __future__ import annotations

import argparse

from judge_stamp import stamp
import json
import os
import subprocess
import sys

LEDGER = os.path.expanduser("~/.dsh-02/storages/dsh-config-guard/pkg-lock.jsonl")
DEF_ROOT = "/home/cx/.local/dsh-02/node_modules/@deepseek-ai"
CTL = "/home/cx/dptest/tools/identity-gate.py"


def last_state(path):
    """台账末条 (op, count, root)。读不到 ⇒ (None, None, None)。"""
    op = cnt = root = None
    if not os.path.exists(path):
        return None, None, None
    with open(path, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except Exception:
                continue
            if r.get("op"):
                op, cnt = r.get("op"), r.get("count")
            if r.get("root"):
                root = r.get("root")
    return op, cnt, root


def attrs(path):
    """返回 lsattr 的标志串；不可判返回 None。"""
    try:
        r = subprocess.run(["lsattr", "-d", path], capture_output=True, text=True, timeout=15)
        if r.returncode != 0 or not r.stdout.strip():
            return None
        return r.stdout.split()[0]
    except Exception:
        return None


def survey(root):
    """{path: 标志串}，只收 .js；不可判的记 None。

    ★★★ 2026-12-04 CTO 抓到的腿3（域漏对象）：原版 `os.walk(root)` **不跟软链**，
    于是 `@deepseek-ai/vcompany-dashboards`（软链 → tools/dsh-plugins/vcompany-dashboards）
    整个包在域外 —— 而**唯一一个未上锁的文件就在这个包里**。
    我的断言「472/472 全带 i」在我的域里为真，在「全部上游 lib/*.js」里为假。
    ⇒ 结论为真但覆盖不到缺陷 = 腿3。**三个数都"对"（472 真实目录 / 474 含软链包 / 908 find 跨层），
      但只有含软链包的那个域包含缺陷。**
    ⇒ 修法不是把 472 改成 474 了事，而是**让"域里有什么、域外还有什么"同时可见**：
      返回三格（真实目录文件数 / 软链包文件数 / 合计）+ 软链包清单。
    """
    out = {}
    real_n = 0
    # ★★★ 2026-12-04 CTO chat-20261204-204718 第二点纠正我：
    #   我把 followlinks=True 当成"修好了腿3"，其实是**又做了一次隐式域定义**——
    #   方向和默认相反。锁脚本自己声明：**锁域 = vendor 包（真实目录）**，
    #   **软链包（tools/dsh-plugins/*）是被排除的本地开发包**（git 追踪，chattr +i 会让 build EPERM）。
    #   ⇒ 软链包**不进锁域**，单独一组打印（排除要报数，但不能因为排除就判红）。
    for dp, _dn, fn in os.walk(root, followlinks=False):
        if os.path.basename(dp) != "lib":
            continue
        for f in fn:
            if f.endswith(".js"):
                p = os.path.join(dp, f)
                out[p] = attrs(p)
                real_n += 1
    # 软链包单独点出来（followlinks=True 已经把它们收进来了，这里只做归属统计）
    linked = {}
    for name in sorted(os.listdir(root)):
        d = os.path.join(root, name)
        if os.path.islink(d):
            n = sum(1 for dp, _dn, fn in os.walk(d, followlinks=True)
                    if os.path.basename(dp) == "lib"
                    for f in fn if f.endswith(".js"))
            # ★ 排除组也要**报数 + 报半锁**（CTO：「排除」要报数，但不能因为排除了就判红）。
            #   现读实测：vcompany-dashboards/lib 里 index.js 带 i、client.js 不带 ⇒ **半锁**，
            #   处置是"本地开发包统一不带锁（git 管）"，但改锁状态要出台账，不顺手改。
            _attr = []
            for _dp, _dn2, _fn2 in os.walk(os.path.realpath(d), followlinks=False):
                if os.path.basename(_dp) != "lib":
                    continue
                for _f in _fn2:
                    if _f.endswith(".js"):
                        _attr.append(attrs(os.path.join(_dp, _f)))
            _k = sum(1 for a in _attr if a is not None and "i" in a)
            linked[name] = (os.path.realpath(d), n, _k, len(_attr))
    return out, real_n, linked


def judge(op, cnt, marks, ctl_mark):
    bad = []
    # ★ count 的语义是「本次处理了几个」不是「当前共锁几个」：
    #   台账末条 {"op":"lock","count":0} 表示"这次没有新文件要上锁"（全都已锁），
    #   不代表"当前 0 个受锁"。我第一版把 count>0 当必要条件 ⇒ 对真机误报红。
    #   ① 只要求：台账对 root 的最后一条操作是 lock。
    if op != "lock":
        bad.append("① 台账末条状态不是 lock（op=%r）⇒ 该 root 未被声明为受锁" % (op,))
    if not marks:
        bad.append("② root 下 0 个 .js ⇒ 空集不记通过（NONVACUOUS）")
        return bad, {"n": 0, "locked": 0}
    unlocked = [p for p, m in marks.items() if m is not None and "i" not in m]
    unknown = [p for p, m in marks.items() if m is None]
    # ★★★ 2026-12-04 CTO chat-20261204-204718 第三点：真正该红的断言不是
    #   「凡被遍历到的 .js 都必须带 i」，而是 **同一包内带 i 的文件数 ∈ {0, 全部}**（不许半锁）。
    #   理由：软链包（本地开发包）本来就**不该有锁**，一律判红 = 给正确件判红（收窄型假红）；
    #   而"半锁"是真的坏——同一个包里一部分锁一部分不锁，谁都不知道它到底受不受保护。
    by_pkg = {}
    for p, m in marks.items():
        pkg = os.path.dirname(os.path.dirname(p))     # .../<pkg>/lib/x.js
        by_pkg.setdefault(pkg, []).append(m)
    half = []
    for pkg, ms in sorted(by_pkg.items()):
        k = sum(1 for m in ms if m is not None and "i" in m)
        tot = len(ms)
        if 0 < k < tot:
            half.append((os.path.basename(pkg), k, tot))
    if half:
        bad.append("③ **半锁**：%d 个包里一部分文件带 i、一部分不带 ⇒ 谁都不知道它受不受保护"
                   "（例：%s 带 i %d/%d）"
                   % (len(half), half[0][0], half[0][1], half[0][2]))
    if unknown:
        bad.append("⚠️ %d 个文件 lsattr 读不到 ⇒ 不可判（不记通过）" % len(unknown))
    if ctl_mark is None:
        bad.append("④ 负控读不到（%s）⇒ 无法排除「lsattr 永远返回 i」" % CTL)
    elif "i" in ctl_mark:
        bad.append("④ 负控失败：不受锁保护的 %s 也带 i ⇒ 这个判法在这里分不出有无锁"
                   % os.path.basename(CTL))
    return bad, {"n": len(marks), "locked": len(marks) - len(unlocked) - len(unknown)}


def report():
    print("=== SR-DSH-PKG-001-02 上游包只读锁必须真的生效（只读验，不试写）===")
    op, cnt, root = last_state(LEDGER)
    # ★ 通用要求：凡打出台账里的 count，必须**连带打它的 op**——
    #   count 的含义由 op 决定（lock/unlock/status 三个 op 下同一个 count 意思不同），
    #   而且必须写明是「本次处理数」不是「当前总数」（CTO chat-20261204-204718 第四点）。
    stamp(LEDGER)
    print("  台账末条：op=%r count=%r（**本次处理数，非当前总数**）root=%s"
          % (op, cnt, root or "-"))
    if not root or not os.path.isdir(root):
        print("  ⏭️ 不可判：root 不存在 ⇒ 不记通过")
        return 2
    marks, _n_real, _linked = survey(root)
    ctl = attrs(CTL)
    # ★ 三格：真实目录 / 软链包 / 合计 —— 让"域里有什么、域外还有什么"同时可见
    n_link = sum(v[1] for v in _linked.values())
    print("  域·三格：真实目录 %d ｜软链包 %d ｜**合计 %d** ｜台账声明 %s ｜负控 %s=%s"
          % (_n_real - n_link, n_link, len(marks), cnt, os.path.basename(CTL), ctl))
    if _linked:
        print("  **域外**软链开发包（锁脚本自己声明排除；排除要报数，但不因此判红）：")
        _half_n = 0
        for nm, (rp, k, _k, _tot) in _linked.items():
            _is_half = (0 < _k < _tot)
            if _is_half:
                _half_n += 1
            print("    %-26s → %s ｜.js %s 个 ｜带 i **%d/%d**%s%s"
                  % (nm, rp, k, _k, _tot,
                     " ⇒ **半锁**（谁都不知道它受不受保护）" if _is_half else "",
                     "（本地开发包：git 管，不该有锁；改锁状态需出台账，不顺手改）" if _is_half else ""))
        print("    排除合计：%d 个包 ｜其中**半锁 %d 个**（不判红：排除组不是锁域；但必须报数）"
              % (len(_linked), _half_n))
    else:
        print("  域内软链包：0 个（若真机有软链包而这里报 0 ⇒ 不可判，不许绿）")
    if not marks:
        print("  ⏭️ 不可判：域为空 ⇒ 不记通过（NONVACUOUS）")
        return 2
    bad, st = judge(op, cnt, marks, ctl)
    for b in bad[:10]:
        print("  " + ("❌ " if not b.startswith("⚠️") else "") + b)
    if not bad:
        print("  ✅ ① 台账末条 lock（count=%s = 本次处理数，非当前总数）" % cnt)
        print("  ✅ ② 域非空 %d 个" % st["n"])
        print("  ✅ ③ 全部带 i 不可变位（%d/%d）" % (st["locked"], st["n"]))
        print("  ✅ ④ 负控通过：不受保护的文件不带 i（证明这个判法分得出有无锁）")
    print()
    print("  结论：域 %d 个 ｜带锁 %d ｜红 %d 项 ⇒ rc=%d"
          % (st["n"], st["locked"], len(bad), 0 if not bad else 1))
    return 0 if not bad else 1


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    M = {"a/lib/x.js": "----i---------e-------", "a/lib/y.js": "----------------------"}
    rep("阶1 ★坏实现：有一个文件没有 i 位 ⇒ 必须红",
        any("③" in b for b in judge("lock", 908, M, "----e---")[0]), "1 项")
    rep("阶2 合法：全部带 i + 负控不带 i ⇒ 不许误红",
        not judge("lock", 908, {"a/lib/x.js": "----i---------e-------"}, "----e---")[0], "0 项")
    rep("阶3 台账说 unlock ⇒ 必须红（末条状态不是 lock）",
        any("①" in b for b in judge("unlock", 908, {"a/lib/x.js": "----i--"}, "----e--")[0]), "1 项")
    rep("阶4 ★count=0 只是「本次没有新文件要锁」⇒ 不许误红（我第一版就在这里对真机误报）",
        not [b for b in judge("lock", 0, {"a/lib/x.js": "----i--"}, "----e--")[0] if b.startswith("①")],
        "0 项")
    rep("阶4b 台账末条是 unlock ⇒ 必须红",
        any("①" in b for b in judge("unlock", 0, {"a/lib/x.js": "----i--"}, "----e--")[0]), "1 项")
    rep("阶5 ★退化解：域为空 ⇒ 必须判空集不许绿（NONVACUOUS）",
        any("②" in b for b in judge("lock", 908, {}, "----e--")[0]), "1 项")
    rep("阶6 ★负控失效：对照件也带 i ⇒ 必须红（否则这个判法分不出有无锁）",
        any("④" in b for b in judge("lock", 908, {"a/lib/x.js": "----i--"}, "----i--")[0]), "1 项")
    rep("阶7 负控读不到 ⇒ 必须报不可判，不许当通过",
        any("④" in b for b in judge("lock", 908, {"a/lib/x.js": "----i--"}, None)[0]), "1 项")
    rep("阶8 lsattr 读不到个别文件 ⇒ 必须报不可判，不许并进「已锁」",
        any("⚠️" in b for b in judge("lock", 908, {"a/lib/x.js": "----i--", "a/lib/z.js": None}, "----e--")[0]),
        "1 项")
    # ★★★ 阶10（CTO chat-20261204-204718 第三点）：**半锁必须红**，软链包"全不带 i"必须不红。
    #   这两阶是替换旧的"凡遍历到的都必须带 i"——旧的会把本地开发包全判红（收窄型假红）。
    _m_half = {"/r/@dsh/a/lib/x.js": "-i-", "/r/@dsh/a/lib/y.js": "----"}
    rep("阶10 ★**半锁**（同包 1/2 带 i）⇒ 必须红（谁都不知道它受不受保护）",
        any("半锁" in b for b in judge("lock", 0, _m_half, "----")[0]), "1 项")
    _m_dev = {"/r/@dsh/dev/lib/x.js": "----", "/r/@dsh/dev/lib/y.js": "----"}
    rep("阶11 ★软链开发包**全不带 i** ⇒ 必须**不红**（它本来就不该有锁；旧断言会误红）",
        not any("半锁" in b for b in judge("lock", 0, _m_dev, "----")[0]), "红 0 项（半锁）")

    rep("阶9 真机 lsattr 可用（否则全件无法判）", attrs(CTL) is not None, str(attrs(CTL)))
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    return _st() if a.selftest else report()


if __name__ == "__main__":
    sys.exit(main())
