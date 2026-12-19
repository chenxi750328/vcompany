#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-DSH-GATE-001-02：闸门的 dry-run 必须①拒绝坏配置 ②**自己不留痕**。

原散文：造坏配置 → dry-run rc≠0，且 `git diff` 后仓库配置哈希未变

★ 两半各是不同的问题，必须分开判：
  ① 「坏配置被拒」= 闸门会红（能红）
  ② 「dry-run 不改生产配置」= 闸门**在失败的路径上也没有副作用**
     第二半比第一半重要：一个"拒绝坏配置但顺手把生产配置换成坏的"闸门，
     比一个"接受坏配置"的闸门更坏——因为它会在你看着红字的时候把生产改掉。
  ⇒ 所以本件的核心判据是 ②，且它**不能用闸门自己的输出来判**（那正是问3：输入不许来自被测物），
     必须由本件**自己前后各算一次真实哈希**。

判据：
  ① 坏配置 dry-run 必须 rc≠0（闸门能红）
  ② 坏配置 dry-run 前后，生产配置 sha256 必须**逐字节不变**（无副作用）
  ③ 坏配置 dry-run 前后，备份文件数不得增加（失败的运行不许留下垃圾）
  ④ 反证：一个好配置 dry-run 必须 rc=0（否则闸门是恒红，恒红会被学会忽略）
  ⑤ 域非空：生产配置文件必须存在且可读

用法：python3 tools/_sr-DSH-GATE-001-02.py [--selftest]
rc：0 绿 ｜ 1 红 ｜ 2 不可判
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATE = os.path.join(ROOT, "tools", "dsh-config-apply.sh")
CONF = "/home/cx/.dsh-02/profiles/web/cordis.patch.yml"
BAKPAT = CONF + ".rollback-*"

_IN_SELFTEST = False

BAD = "this: is: not: valid: yaml: at: all\n  - [unclosed\n\ttab-indent: true\n"


def sha(path):
    if not os.path.exists(path):
        return None
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def nbak(conf=None):
    # ★ 备份模式必须由 conf 参数推出，不许写死模块常量：
    #   写死的话，自证里对临时 conf 造出的备份永远数不到 ⇒ 阶5 是空触发。
    return len(glob.glob((conf or CONF) + ".rollback-*"))


def _assert_dry(argv):
    """★ CTO chat-20261204-194628 §五① 要求：
    本件除 --dry-run 之外的**任何路径**都必须被锁死 —— 不许靠"闸门不出错"当保险。
    2026-12-04 两次事故的根因正是：闸门 dry-run 会真 cp，中途被打断就停在候选件上。
    所以本件只允许发 --dry-run；要跑真 apply 必须显式 --allow-prod 且本件自证时一律禁止。
    """
    if "--dry-run" not in argv:
        raise SystemExit(
            "拒绝执行：本判据只允许调用闸门 --dry-run（argv=%r）。\n"
            "  真 apply 会写生产配置；要显式跑必须 --allow-prod，且自证期间一律禁止。"
            % (argv,))
    if _IN_SELFTEST and "--allow-prod" in argv:
        raise SystemExit("拒绝执行：自证期间不许 --allow-prod")


def dry(path, gate=None, timeout=180):
    # ★★★ 2026-12-04 事故：本函数原来写死用模块常量 GATE，**忽略调用方传进来的 gate 参数**。
    #   于是自证里我传的是假闸门，实际跑的却是**真闸门 tools/dsh-config-apply.sh**——
    #   假闸门只是摆设，被判的对象从来不是参数。
    #   后果（当场发生）：真闸门被我的自证反复调用，**把生产配置
    #   /home/cx/.dsh-02/profiles/web/cordis.patch.yml 覆盖成了 6 字节的 "ok: 1"**，
    #   并留下 7 个备份。所幸 dsh-config-guard 每分钟比对哈希、自动回滚，配置在 19:22:20 被还原
    #   （sha256 66d6109c… 90435 B，服务 active、NRestarts 0，未重启）。
    #   ⇒ 教训不是"小心点"，是：**被测对象必须来自参数，且自证要断言"我真的在跑那个参数"**。
    g = gate or GATE
    assert os.path.abspath(g) != os.path.abspath(GATE) or not _IN_SELFTEST, \
        "自证禁止调用真实闸门（会改生产配置）"
    _argv = [g, path, "--dry-run"]
    _assert_dry(_argv)          # ★ 死锁：非 --dry-run 一律拒绝（不依赖闸门自律）
    r = subprocess.run(["bash", g, path, "--dry-run"], capture_output=True, text=True,
                       timeout=timeout, cwd=ROOT)
    return r.returncode, ((r.stdout or "") + (r.stderr or "")).strip().splitlines()[-1:] or [""]


def judge(gate, conf, bad_text, good_src=None, do_run=True):
    bad = []
    if not os.path.exists(gate):
        bad.append("⑤ 闸门不存在：%s" % gate)
    if not os.path.exists(conf):
        bad.append("⑤ 生产配置不存在：%s ⇒ 空集不记通过（NONVACUOUS）" % conf)
    if bad or not do_run:
        return bad, {}

    d = tempfile.mkdtemp(prefix="gate-")
    badf = os.path.join(d, "bad.yml")
    open(badf, "w", encoding="utf-8").write(bad_text)

    h0, b0 = sha(conf), nbak(conf)
    rc, tail = dry(badf, gate)
    h1, b1 = sha(conf), nbak(conf)

    if rc == 0:
        bad.append("① 坏配置 dry-run **rc=0** ⇒ 闸门不会红（它接受了一份语法非法的配置）")
    if h0 != h1:
        bad.append("② ★坏配置 dry-run **改了生产配置**（%s… → %s…）⇒ 失败的路径上有副作用，"
                   "这比「接受坏配置」更坏" % (h0[:12] if h0 else "无", h1[:12] if h1 else "无"))
    if b1 > b0:
        bad.append("③ 坏配置 dry-run 留下 %d 个新备份 ⇒ 失败的运行不许留垃圾" % (b1 - b0))

    if good_src:
        goodf = os.path.join(d, "good.yml")
        open(goodf, "w", encoding="utf-8").write(good_src)
        rc2, tail2 = dry(goodf, gate)
        h2 = sha(conf)
        if rc2 != 0:
            bad.append("④ 好配置 dry-run rc=%s ≠ 0 ⇒ 闸门是恒红，恒红会被学会忽略（比假绿更坏）：%s"
                       % (rc2, tail2[0][:80]))
        if h2 != h0:
            bad.append("② ★好配置 dry-run 也改了生产配置（dry-run 就该什么都不做）")
    return bad, {"rc_bad": rc, "sha0": h0, "sha1": h1, "bak0": b0, "bak1": b1}


def report():
    print("=== SR-DSH-GATE-001-02 闸门 dry-run：能红 + 且不留痕 ===")
    if not os.path.exists(GATE):
        print("  ⏭️ 不可判：闸门不存在")
        return 2
    if not os.path.exists(CONF):
        print("  ⏭️ 不可判：生产配置不存在 ⇒ 空集不记通过")
        return 2
    good = None
    try:
        good = open(CONF, encoding="utf-8").read()
    except Exception:
        pass
    # ★ 好配置样本取"生产件本身"：它一定是合法且当前在跑的 —— 不另造，
    #   避免"我造的好配置其实不合法"这种夹具自欺。
    bad, st = judge(GATE, CONF, BAD, good_src=good)
    print("  域：闸门 %s ｜生产配置 %s（%s B）｜坏配置样本 %d B"
          % (os.path.basename(GATE), os.path.basename(CONF),
             (os.path.getsize(CONF) if os.path.exists(CONF) else "?"), len(BAD)))
    print("  现读：坏配置 dry-run rc=%s ｜生产 sha256 %s…→%s… ｜备份 %s→%s"
          % (st.get("rc_bad"), (st.get("sha0") or "")[:12], (st.get("sha1") or "")[:12],
             st.get("bak0"), st.get("bak1")))
    for b in bad[:8]:
        print("  ❌ " + b)
    if not bad:
        print("  ✅ ① 坏配置被判红（rc≠0）")
        print("  ✅ ② dry-run 前后生产配置逐字节不变")
        print("  ✅ ③ 失败路径不留备份垃圾")
        print("  ✅ ④ 好配置 dry-run rc=0（不是恒红）")
    print()
    print("  结论：红 %d 项 ⇒ rc=%d" % (len(bad), 0 if not bad else 1))
    return 0 if not bad else 1


def _st():
    global _IN_SELFTEST
    _IN_SELFTEST = True
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    d = tempfile.mkdtemp(prefix="gst-")
    conf = os.path.join(d, "prod.yml")
    open(conf, "w").write("ok: 1\n")
    bad_text = "not: valid: yaml\n"

    _n = [0]

    def mk(script):
        # ★★★ 每次必须新建**不同文件名**。原来固定写 "gate.sh"：
        #   于是 g1/g2/g3/g4/g5 全是同一个文件的多个别名，
        #   到阶7 时 gate.sh 里装的是阶5 的脚本 ⇒ 我以为在测 g1，实际在测 g5。
        #   ⇒ 这是今天第三次「我以为的被测对象不是真实的被测对象」：
        #     ①dry() 写死模块常量 GATE 忽略参数 ②nbak() 写死 CONF ③mk() 写死文件名。
        #   共同形态：**参数存在，但函数体没真的用它。**
        _n[0] += 1
        g = os.path.join(d, "gate-%02d.sh" % _n[0])
        open(g, "w").write(script)
        os.chmod(g, 0o755)
        return g

    # ① 拒绝坏配置 + 不留痕
    g1 = mk('#!/bin/bash\n[ -f "$1" ] || exit 96\ngrep -q "not: valid" "$1" && exit 1\nexit 0\n')
    rep("阶1 合法闸门：坏配置 rc≠0 且不动生产 ⇒ 不许误红",
        not judge(g1, conf, bad_text, "ok: 1\n")[0], "0 项")
    # ② 接受坏配置
    g2 = mk('#!/bin/bash\nexit 0\n')
    rep("阶2 ★坏实现：坏配置也 rc=0 ⇒ 必须红（闸门不会红）",
        any("①" in b for b in judge(g2, conf, bad_text)[0]), "1 项")
    # ③ 拒绝但顺手改生产
    g3 = mk('#!/bin/bash\necho "BROKEN" > %s\nexit 1\n' % conf)
    b3 = judge(g3, conf, bad_text)[0]
    rep("阶3 ★★最坏的形态：拒绝坏配置但**把生产配置改坏** ⇒ 必须红（② 无副作用）",
        any("②" in b for b in b3), "1 项")
    open(conf, "w").write("ok: 1\n")      # 复原
    # ④ 恒红
    g4 = mk('#!/bin/bash\nexit 1\n')
    rep("阶4 恒红闸门：好配置也 rc≠0 ⇒ 必须红（④ 反证）",
        any("④" in b for b in judge(g4, conf, bad_text, "ok: 1\n")[0]), "1 项")
    # ⑤ 留垃圾
    g5 = mk('#!/bin/bash\ntouch %s.rollback-fake\nexit 1\n' % conf)
    rep("阶5 失败路径留备份垃圾 ⇒ 必须红（③）",
        any("③" in b for b in judge(g5, conf, bad_text)[0]), "1 项")
    for f in glob.glob(conf + ".rollback-*"):
        os.remove(f)
    # ⑥ 空集
    rep("阶6 ★退化解：生产配置不存在 ⇒ 必须判空集不许绿（NONVACUOUS）",
        any("⑤" in b for b in judge(g1, "/nonexistent/p.yml", bad_text)[0]), "1 项")
    # ⑦ 无副作用的实现不许被误判
    rep("阶7 dry-run 好配置也 rc=0 且不动生产 ⇒ 阶1 的 ④ 不误红",
        not [b for b in judge(g1, conf, bad_text, "ok: 1\n")[0] if b.startswith("④")], "0 项")
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    return _st() if a.selftest else report()


if __name__ == "__main__":
    sys.exit(main())
