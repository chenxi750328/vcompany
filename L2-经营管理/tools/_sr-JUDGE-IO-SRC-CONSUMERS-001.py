#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-JUDGE-IO-SRC-CONSUMERS-001 · 五键 SRC 契约的**消费侧**核验（不是 helper 侧）

【依据】CTO chat-20261204-222957-a4ad81 §二：消费侧空验探针
  他发现 judge_io 的五个键在自己自证里全对，但**三个消费者一个都没传 src=**
  ⇒ 「第 5 键只活在我自己的自证里」。这是「在 helper 里验过比在消费者里验过便宜」的必然后果。
  ⇒ 落地：把"在消费者里验"的成本压到比"只在 helper 里验"更低。

【本件做三件事】
  ① 静态（按 AST，不按行）：每个 `emit_domain(...)` 调用点**必须**有 `src=` 关键字实参。
     按行 grep 会漏掉跨行写法（我第一版就漏了，见我自己的件 LEDGER/OPS-BOARD 两处跨行）。
  ② 探针（行为）：import judge_io 真调一次**不传 src** 的 emit_domain
     ⇒ 必须打出 JUDGE_IO_NO_SRC（宽限期内是告警，之后是 rc=2 的判据）
  ③ 宽限期（时间）：把 `now=` 注入到宽限期之后 ⇒ 必须变成"域不可引用"
     ★ 只验"现在有告警"不够：宽限期一过行为必须变，而这一步没人会自发去跑。

【rc】0 全部消费者传了 src 且探针两端都对 ｜1 有消费者没传 src ｜2 judge_io 读不到
"""
from __future__ import annotations

import ast
import datetime
import io
import os
import sys
import contextlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_io import emit_domain   # noqa: E402
from judge_io import SRC_GRACE_UNTIL  # noqa: E402
from judge_stamp import stamp      # noqa: E402
from judge_rc import declare       # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCAN = os.path.join(ROOT, "tools")


def call_sites(path):
    """返回 [(lineno, has_src_kw, is_selftest_fixture)]。AST 级，跨行写法也算。"""
    src = open(path, encoding="utf-8", errors="replace").read()
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return None
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        name = getattr(fn, "attr", None) or getattr(fn, "id", None)
        if name != "emit_domain":
            continue
        has = any(k.arg == "src" for k in node.keywords)
        out.append((node.lineno, has))
    return out


def scan():
    """域 = tools/ 下所有 .py 里的 emit_domain 调用点。
    ★ 本件自己的调用点（负控夹具：故意不传 src）**计入 DOMAIN、单列 EXCLUDED、不进 CONSIDERED/missing**
    （CTO chat-20261204-234044-ffb5f0/8ec18a48：域在无声处缩小了 2 ⇒ 输出必须明说排除了几处、为什么；
      朴素 AST 扫的人拿到 18/2 会判"我的件报错了"——排除是对的，但**不打印排除=病**）。"""
    sites, missing, files, self_sites = [], [], 0, []
    self_name = os.path.basename(__file__)
    for fn in sorted(os.listdir(SCAN)):
        if not fn.endswith(".py"):
            continue
        p = os.path.join(SCAN, fn)
        cs = call_sites(p)
        if cs is None or not cs:
            continue
        if fn == self_name:
            for ln, has in cs:
                self_sites.append((ln, has))
            continue
        files += 1
        for ln, has in cs:
            sites.append((fn, ln, has))
            if not has:
                missing.append((fn, ln))
    return sites, missing, files, self_sites


def probe():
    """消费侧空验探针：真调 emit_domain，看它说什么。"""
    res = {}
    # ① 不传 src、宽限期内 ⇒ 必须有告警
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        emit_domain(domain=3, excluded=0, unit="项")
    res["warn_in_grace"] = "JUDGE_IO_NO_SRC" in buf.getvalue()
    res["head_grace"] = buf.getvalue().splitlines()[:2]
    # ② 不传 src、宽限期之后 ⇒ 必须明说"域不可引用 / rc=2"
    buf2 = io.StringIO()
    after = datetime.datetime.fromisoformat(SRC_GRACE_UNTIL) + datetime.timedelta(days=1)
    # ★★ 这里必须捕 SystemExit：judge_io 在宽限期后是 **raise SystemExit(2)**，不是返回码。
    #   我第一版没捕 ⇒ 探针把整个自证进程带走了，输出停在阶3、**没有 traceback**（rc=0 假象）。
    #   ⇒ 「探针要能测出那个行为」，探针自己必须先活过被测行为。
    res["after_grace_exit"] = None
    try:
        with contextlib.redirect_stdout(buf2):
            emit_domain(domain=3, excluded=0, unit="项", now=after)
    except SystemExit as e:
        res["after_grace_exit"] = e.code
    res["no_src_after_grace"] = ("rc=2" in buf2.getvalue() or "不可引用" in buf2.getvalue())
    res["after_grace_rc2"] = (res["after_grace_exit"] == 2)
    res["head_after"] = buf2.getvalue().splitlines()[:2]
    # ③ 传了 src ⇒ 干净（正控：不许给正常调用加告警）
    buf3 = io.StringIO()
    with contextlib.redirect_stdout(buf3):
        emit_domain(domain=3, excluded=0, unit="项", src=SCAN)
    res["clean_with_src"] = "JUDGE_IO_NO_SRC" not in buf3.getvalue()
    res["head_clean"] = buf3.getvalue().splitlines()[:2]
    return res


def _allok(pr):
    return all(pr[k] for k in ("warn_in_grace", "no_src_after_grace", "after_grace_rc2", "clean_with_src"))


def report():
    declare(uses=(0, 1, 2), note="tools/ 读不到 / judge_io 不可 import")
    print("=== 五键 SRC 契约的消费侧核验（不是 helper 侧）===")
    print("  问句：这个键**在消费者里**有人用吗，还是只活在 helper 的自证里？")
    if not os.path.isdir(SCAN):
        print("  ⏸️ rc=2 不可判：%s 不存在" % SCAN)
        return 2
    stamp(os.path.join(ROOT, "tools", "judge_io.py"))
    sites, missing, files, self_sites = scan()
    if not sites:
        print("  ⏸️ rc=2 不可判：tools/ 下 0 处 emit_domain 调用（域空 ⇒ 空集不许绿）")
        return 2
    # ★ 域三口径（CTO 8ec18a48 的格式）：DOMAIN=全部调用点（含本件）｜EXCLUDED=本件负控夹具｜CONSIDERED=真判的
    self_nosrc = ",".join("L%d" % ln for ln, has in self_sites if not has) or "无"
    print("  DOMAIN=%d EXCLUDED=%d CONSIDERED=%d ｜ 排除原因=本件自证负控夹具（故意不传 src：%s）"
          % (len(sites) + len(self_sites), len(self_sites), len(sites), self_nosrc))
    print("  域名 = **emit_domain 调用点**（不是文件数）｜CONSIDERED %d 处，分布在 %d 件" % (len(sites), files))
    print("  ① 静态（AST）：有 src= 的 %d 处 ｜**没有 src= 的 %d 处**" % (len(sites) - len(missing), len(missing)))
    for fn, ln in missing[:10]:
        print("    ❌ %s:%d 调 emit_domain 但**没传 src=** ⇒ 第 5 键在这个消费者身上是空的" % (fn, ln))
    if len(missing) > 10:
        print("    …另有 %d 处" % (len(missing) - 10))
    # ★ 12-06 宽限期到期（SRC_GRACE_UNTIL 之后）会死的件清单（CTO f117d979：注入 now= 到 12-06 之后，
    #   跑全仓所有消费者，报出会死的件。今天算，不等那天。）
    #   死法 = emit_domain 无 src ⇒ 宽限后 raise SystemExit(2) ⇒ 消费者直接退出，走不到自己的 rc 逻辑。
    dead = sorted(set(fn for fn, _ in missing))
    if dead:
        print("  ☠️ 12-06 到期会死的件清单（调用点没传 src=，宽限后 SystemExit(2)）：共 %d 件" % len(dead))
        for fn in dead:
            lns = [ln for f2, ln in missing if f2 == fn]
            print("    - tools/%s ｜ %d 处：%s" % (fn, len(lns), ",".join("L%d" % x for x in lns)))
    else:
        print("  ☠️ 12-06 到期会死的件清单：空（CONSIDERED 的 %d 处调用点都传了 src=）" % len(sites))
    pr = probe()
    print("  ② 探针（行为，真调 judge_io）：")
    print("     %s 不传 src、宽限期内 ⇒ 出现 JUDGE_IO_NO_SRC｜%s"
          % ("✅" if pr["warn_in_grace"] else "❌", (pr["head_grace"] or [""])[0][:96]))
    print("     %s 不传 src、宽限期之后 ⇒ 域不可引用/rc=2｜%s"
          % ("✅" if pr["no_src_after_grace"] else "❌", (pr["head_after"] or [""])[0][:96]))
    print("     %s 传了 src ⇒ 不告警（正控：不许给正常调用加噪声）｜%s"
          % ("✅" if pr["clean_with_src"] else "❌", (pr["head_clean"] or [""])[0][:96]))
    bad = len(missing)
    print("  ★ 为什么按 AST 不按行：我第一次用 grep 过滤 src= 判，把我自己两处**跨行写法**"
          "（emit_domain(... 换行后 src=...) 误报成没传 ⇒ 假红。")
    print("  TODO(域)=只核 `src=` 这个关键字存在，**不核它的值对不对**（值是否指向真域要另判）")
    print("  ③ 宽限期之后：SystemExit code = %s（judge_io 用 raise SystemExit(2) 不是返回码 ⇒ "
          "**任何消费者在宽限期后都会直接退出**，不会走到自己的 rc 逻辑）" % pr["after_grace_exit"])
    print("  结论：静态缺 %d 处 ｜探针 %d/3 ⇒ rc=%d"
          % (bad, sum(1 for k in ("warn_in_grace", "no_src_after_grace", "clean_with_src") if pr[k]),
             0 if (not bad and _allok(pr)) else 1))
    return 0 if (not bad and _allok(pr)) else 1


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    import tempfile
    d = tempfile.mkdtemp(prefix="jiosrc-")

    def mk(name, src):
        p = os.path.join(d, name)
        open(p, "w", encoding="utf-8").write(src)
        return p

    # 阶1 单行传了 src ⇒ 不报
    p1 = mk("a.py", "from judge_io import emit_domain\nemit_domain(1, unit='项', src='/x')\n")
    rep("阶1 单行写法传了 src ⇒ 认（不报缺）", all(h for _, h in call_sites(p1)))
    # 阶2 ★跨行写法传了 src ⇒ **必须也认**（按行 grep 会假红）
    p2 = mk("b.py", "from judge_io import emit_domain\nemit_domain(1, unit='项',\n            src='/x')\n")
    rep("阶2 ★★跨行写法传了 src ⇒ 必须认（按行 grep 会把它当没传 ⇒ 假红）",
        all(h for _, h in call_sites(p2)))
    # 阶3 ★真没传 ⇒ 必须抓出来
    p3 = mk("c.py", "from judge_io import emit_domain\nemit_domain(1, unit='项')\n")
    rep("阶3 ★★真没传 src ⇒ 必须抓出来", [h for _, h in call_sites(p3)] == [False])
    # 阶4 ★探针：宽限期内必须告警
    pr = probe()
    rep("阶4 ★★探针：不传 src（宽限期内）⇒ 必须出现 JUDGE_IO_NO_SRC", pr["warn_in_grace"])
    # 阶5 ★★宽限期之后行为必须变（否则"有告警"就等于"永远只是告警"）
    #   ★ 两端都断：既要"话说对"（不可引用/rc=2），也要"码真的是 2"（SystemExit(2)）。
    #   只断一句话会被"改文案就能消掉"绕过（教人假修复的灯）。
    rep("阶5 ★★注入 now=宽限期之后 ⇒ 必须说域不可引用**且** SystemExit code == 2",
        pr["no_src_after_grace"] and pr["after_grace_rc2"],
        "code=%s ｜%s" % (pr["after_grace_exit"], (pr["head_after"] or [""])[0][:60]))
    # 阶6 正控：传了 src 不许告警
    rep("阶6 正控：传了 src ⇒ 不许告警（不给正常调用加噪声）", pr["clean_with_src"])
    # 阶7 ★ 本件/他件分账（CTO 8ec18a48：朴素 AST 扫到 18/2 vs 我报 16/0 ⇒ 差 2 = 本件负控被静默排除；
    #   排除是对的，但**不打印排除=病**。DOMAIN=全部 ｜EXCLUDED=本件｜CONSIDERED=真判的）
    d2 = tempfile.mkdtemp(prefix="jiosrc2-")
    self_name = os.path.basename(__file__)
    open(os.path.join(d2, "other-ok.py"), "w", encoding="utf-8").write("emit_domain(1, src='/x')\n")
    open(os.path.join(d2, "other-bad.py"), "w", encoding="utf-8").write("emit_domain(1)\n")
    # 本件同名件：2 处调用（1 无 src 负控 + 1 正控）
    open(os.path.join(d2, self_name), "w", encoding="utf-8").write("emit_domain(1)\nemit_domain(2, src='/x')\n")
    saved = SCAN
    globals()["SCAN"] = d2
    try:
        s_sites, s_missing, s_files, s_self = scan()
    finally:
        globals()["SCAN"] = saved
    rep("阶7 ★ 本件/他件分账：DOMAIN=4 EXCLUDED=2 CONSIDERED=2，本件负控**不进** missing",
        len(s_sites) == 2 and len(s_self) == 2 and s_files == 2 and s_missing == [("other-bad.py", 1)])
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    return _st() if a.selftest else report()


if __name__ == "__main__":
    sys.exit(main())
