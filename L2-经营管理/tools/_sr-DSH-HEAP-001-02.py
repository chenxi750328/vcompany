#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-DSH-HEAP-001-02：node 堆上限已抬高，且 drop-in 真的在。

原文：「`systemctl --user show -p LimitAS dsh-02-web.service`；drop-in 文件存在
       （`~/.config/systemd/user/dsh-02-web.service.d/heap.conf`）」

判据三条：
  ① drop-in 文件必须存在且非空
  ② 该单元的 LimitAS 不得是 infinity 之外的「未设置」形态 —— 实际验收要求：LimitAS 有值且可读
  ③ drop-in 里必须真的写了内存相关设置（Node 的 --max-old-space-size 或 LimitAS），
     否则文件在但不生效 = 「有文件没配置」

用法：python3 tools/_sr-DSH-HEAP-001-02.py [--selftest]
rc：0 绿 ｜ 1 红 ｜ 2 不可判
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys

UNIT = "dsh-02-web.service"
DROPIN = os.path.expanduser("~/.config/systemd/user/%s.d/heap.conf" % UNIT)
# ★★ R-20261229（CTO 2026-12-04，由我的「防收窄比防放松更容易被破坏」升格）：
#   ① 判据件必须列出 ACCEPTED_FORMS —— 它认哪几种写法，人读可核
#   ② 自证里**每种写法各一条绿阶**（证明"我没有偷偷收窄"）
#   ③ 负控只许拿「完全不含 X」的内容验红（不许拿"另一种写法"当负控）
#   为什么：收窄的人会觉得自己在改进（"必须出现 --max-old-space-size" 更具体），
#   结果 MemoryMax / LimitAS 这些**生产里真的生效**的写法被判红 ⇒ 收窄型假红。
# ★ 自证里**实际用过**的写法模板（阶7/7b/7c/8 共用同一份，避免两处列表漂移）
_SELFTEST_TPLS = (
    "[Service]\nEnvironment=NODE_OPTIONS=--max-old-space-size=8192\n",
    "[Service]\nLimitAS=8G\n",
    "[Service]\nLimitDATA=8G\n",
    "[Service]\nMemoryMax=8G\n",
)

ACCEPTED_FORMS = [
    "max-old-space-size=N",   # Node 选项写法（V8 堆上限）
    "LimitAS=N",              # systemd 地址空间上限
    "LimitDATA=N",            # systemd 数据段上限
    "MemoryMax=N",            # systemd cgroup v2 内存上限
]
KEY = re.compile(r"max-old-space-size=\d+|LimitAS=|LimitDATA=|MemoryMax=")


def show_limit(unit=UNIT):
    try:
        r = subprocess.run(["systemctl", "--user", "show", "-p", "LimitAS", unit],
                           capture_output=True, text=True, timeout=10)
        if r.returncode != 0:
            return None, "systemctl rc=%d" % r.returncode
        for ln in (r.stdout or "").splitlines():
            if ln.startswith("LimitAS="):
                return ln.split("=", 1)[1].strip(), "ok"
        return None, "输出里没有 LimitAS="
    except Exception as e:
        return None, str(e)[:60]


def judge(dropin_text, limit):
    """返回问题列表；空列表=绿。"""
    bad = []
    if dropin_text is None:
        # 阶号：阶1（CTO 门禁：决定结论的分支必须有阶号）
        bad.append("① drop-in 文件不存在")
    elif not dropin_text.strip():
        # 阶号：阶2（CTO 门禁：决定结论的分支必须有阶号）
        bad.append("① drop-in 文件存在但为空")
    elif not KEY.search(dropin_text):
        # 阶号：阶3（CTO 门禁：决定结论的分支必须有阶号）
        bad.append("③ drop-in 在但没写任何内存设置（有文件没配置）")
    if limit is None:
        # 阶号：阶4（CTO 门禁：决定结论的分支必须有阶号）
        bad.append("② LimitAS 读不到")
    return bad


def report():
    print("=== SR-DSH-HEAP-001-02 堆上限 + drop-in ===")
    text = open(DROPIN, encoding="utf-8").read() if os.path.exists(DROPIN) else None
    limit, why = show_limit()
    # ★ 2026-12-04 补「域」：本件是单对象判据，域=1，但**必须报出来**。
    #   来源：CTO「任何排除都是域的减法，减法必须报数」/ 我自己的口径「报绿必须报域」。
    #   我盘自己 16 件时发现本件输出里没有"域"这个数 ⇒ 复核者无法判断我到底看了几个对象。
    print("  ACCEPTED_FORMS（R-20261229①：本件认哪几种写法，人读可核）：%s"
          % " ｜ ".join(ACCEPTED_FORMS))
    print("  域：drop-in **1 个**（单对象判据）｜不在域内的对象数：0（本件不排除任何对象）")
    print("  drop-in：%s ｜ %s" % (DROPIN, ("存在 %d B" % len(text.encode())) if text is not None else "不存在"))
    print("  LimitAS：%s（%s）" % (limit if limit is not None else "读不到", why))
    if limit is None:
        print("  ⏭️ 不可判：查不到该单元（不是「没设置」）")
        return 2
    bad = judge(text, limit)
    for b in bad:
        print("  ❌ " + b)
    if not bad:
        print("  ✅ ① drop-in 存在且非空")
        print("  ✅ ② LimitAS 可读：%s" % limit)
        print("  ✅ ③ drop-in 里确有内存设置：%s" % ", ".join(sorted(set(KEY.findall(text)))[:3]))
    return 0 if not bad else 1


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    rep("阶1 坏实现：drop-in 不存在 ⇒ 必须红", judge(None, "infinity"), "1 条")
    rep("阶2 坏实现：drop-in 空文件 ⇒ 必须红", judge("   \n", "infinity"), "1 条")
    rep("阶3 ★退化解：drop-in 在但没写内存设置 ⇒ 必须红（有文件没配置）",
        judge("# 随便写点注释\n", "infinity"), "1 条")
    rep("阶4 坏实现：LimitAS 读不到 ⇒ 必须红", judge("LimitAS=8G\n", None), "1 条")
    rep("阶5 合法实现：LimitAS=8G + drop-in 有设置 ⇒ 不许误红",
        not judge("LimitAS=8G\n", "infinity"), "0 条")
    rep("阶6 合法实现：--max-old-space-size 也算内存设置（要求不得收窄）",
        not judge("[Service]\nEnvironment=NODE_OPTIONS=--max-old-space-size=8192\n", "infinity"), "0 条")
    rep("阶7 合法实现：MemoryMax 也算（不绑定单一写法）",
        not judge("[Service]\nMemoryMax=8G\n", "infinity"), "0 条")
    # ★★ R-20261229 第②条：**ACCEPTED_FORMS 里每种写法各一条绿阶**
    #   漏一种就是"偷偷收窄"——那种写法在生产里生效，却被我的判据判红。
    rep("阶7b 合法实现：LimitDATA 也算（R-20261229 ④ 逐写法验绿）",
        not judge("[Service]\nLimitDATA=8G\n", "infinity"), "0 条")
    rep("阶7c ★ACCEPTED_FORMS 四种写法**全部**有绿阶覆盖（防偷偷收窄）",
        all(not judge(tpl, "infinity") for tpl in _SELFTEST_TPLS), "4/4")
    # ★★★ 阶8（CTO chat-20261204-211321 第二点）：ACCEPTED_FORMS 与自证覆盖必须是**集合双向包含**，
    #   不是"条数相等"。理由（CTO 原话）：写 4 个绿阶、其中 2 个都在验 LimitAS，条数照样 4==4，
    #   而 LimitDATA 仍无背书。**报条数会被凑数糊，报集合才看得出缺哪一个。**
    #   两个方向都打出来：形式集合 / 已验集合 / 差集（各自为空才算绿）。
    _forms = {f.split("=")[0] for f in ACCEPTED_FORMS}
    # ★★ 关键：「已验集合」**不许用 KEY 自己算**——
    #   用 KEY 算 ⇒ 幽灵写法（KEY 不认的写法）永远进不了这个集合 ⇒ 反向差集恒为空 ⇒ 那一半是空验。
    #   这是今天那条"同一个东西既当靶子又当答案"的第 N 次：KEY 既是被验对象，又是取数工具。
    #   ⇒ 用一条**更宽**的独立正则扒夹具里的内存类键名。
    _WIDE = re.compile(r"\b((?:Limit|Memory)[A-Za-z]*|max-old-space-size)\s*=")
    _verified = set()
    for _t in _SELFTEST_TPLS:
        for _m in _WIDE.finditer(_t):
            _verified.add(_m.group(1))
    _miss = sorted(_forms - _verified)      # 认了但没验 ⇒ 生产里生效的写法无绿阶
    _ghost = sorted(_verified - _forms)     # 验了但不认 ⇒ 幽灵写法
    print("    形式集合 %d ｜已验集合 %d ｜差集：认了没验 %s ｜验了不认 %s"
          % (len(_forms), len(_verified), _miss or "∅", _ghost or "∅"))
    rep("阶8 ★★ACCEPTED_FORMS ⊇/⊆ 自证覆盖（双向集合，不是条数相等）",
        not _miss and not _ghost, "认了没验 %s ｜验了不认 %s" % (_miss or "∅", _ghost or "∅"))

    # ★ 阶9（2026-12-04 补）：limit 读不到 ⇒ 必须 rc=2。
    #   来源同上：coverage 交叉发现这条「不可判」分支从没被自证跑到。
    _orig = show_limit
    try:
        globals()["show_limit"] = lambda: (None, "探针强制读不到")
        rep("阶9 ★不可判路径：查不到 LimitAS（≠没设置）⇒ 必须 rc=2",
            report() == 2, "rc=2")
    finally:
        globals()["show_limit"] = _orig
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    return _st() if a.selftest else report()


if __name__ == "__main__":
    sys.exit(main())
