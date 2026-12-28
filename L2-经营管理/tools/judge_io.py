#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据输出契约：域与排除必须**结构化**打印，不许只在散文里写。

★ 由来（测试席 2026-12-04 20:37 自审报告）：
  他按「减法必须报数」扫自己 16 件判据的输出，报 3 条缺域，复核后 **2 条是假缺陷（67%）**——
  因为判据报域至少有四种写法（「域：N」/「共 N ｜已锁 M」/「X 张：合规 a ｜不合规 b」/「行 N」），
  任何按字面扫的实现都会把"换了写法的正确件"报成缺陷。
  ⇒ 结论：这条规则**不能靠扫散文机判**，必须让判据自己打一行固定格式。

契约（一行，四个键必须齐，顺序固定，空格分隔）：
    DOMAIN=<被考量的对象总数> EXCLUDED=<其中被排除的个数> CONSIDERED=<实际判的个数> UNIT=<单位名>
  不变式：DOMAIN == EXCLUDED + CONSIDERED（不成立 ⇒ 打 JUDGE_IO_BAD 并以 2 退，判据自身有罪）

用法：
    from judge_io import emit_domain
    emit_domain(domain=13136, excluded=0, unit="行")          # 全量
    emit_domain(domain=93, excluded=0, considered=93, unit="张卡")
机判（将来）：只看这一行，不扫散文。
"""
from __future__ import annotations

import os   # ★ 2026-12-04：加 empty_domain_rc 时漏了这行——NameError 当场炸（不是被吞的那种，好）

SRC_GRACE_UNTIL = "2026-12-06T00:00:00+08:00"   # 五键契约宽限期：此日期前缺 SRC 只告警，过期即 rc=2


def _now():
    import datetime
    return datetime.datetime.now().astimezone()


def emit_domain(domain: int, excluded: int = 0, considered: int | None = None,
                unit: str = "项", src: str | None = None, now=None) -> str:
    """五键契约。★ 第 5 键 SRC 由测试席 2daae2 提出（我采纳）：

    DOMAIN 只能证明「我算得对」（加法自洽），不能证明「我算的是该算的东西」（域选对）。
    今天所有事故（他 68.2%、我 3370）都不是算错，是**域选错**。
    ⇒ SRC 打印被读输入的绝对路径 + 行数 + mtime_ns；缺失 ⇒ 宽限期内告警，过期 rc=2。
    """
    if considered is None:
        considered = domain - excluded
    line = "DOMAIN=%d EXCLUDED=%d CONSIDERED=%d UNIT=%s" % (domain, excluded, considered, unit)
    print(line)
    print(_src_line(src))
    if domain != excluded + considered:
        print("JUDGE_IO_BAD: 不变式不成立（DOMAIN != EXCLUDED + CONSIDERED）⇒ 判据自身有罪，rc=2")
        raise SystemExit(2)
    if src is None:
        cur = now or _now()
        import datetime
        grace = datetime.datetime.fromisoformat(SRC_GRACE_UNTIL)
        if cur >= grace:
            print("JUDGE_IO_NO_SRC: 缺 SRC（输入源）⇒ 域不可引用，rc=2"
                  "（宽限期至 %s，已过）" % SRC_GRACE_UNTIL)
            raise SystemExit(2)
        print("JUDGE_IO_NO_SRC: 缺 SRC ⇒ 域不可引用（宽限期内只告警，%s 起 rc=2）" % SRC_GRACE_UNTIL)
    return line


def empty_domain_rc(src_path: str | None, readable: bool = True, quiet: bool = False) -> int:
    """域为空时该返什么码 —— 按「谁负责」分派（CTO chat-20261204-214253 §二）。

    【为什么不能一律 rc=2】"空集不许绿 ⇒ rc=2"这句把两件事合并了：
      ① **退化解**：域该有东西、判据自己一条没判 ⇒ **判据坏了 ⇒ rc=1**（可判的坏）
      ② **不可判**：输入源不存在/读不到/解析失败 ⇒ **环境给不出 ⇒ rc=2**（我判不了）
    合并的后果是一条洗白链：清空输入件 ⇒ 判据说"我判不了" ⇒ 没人需要修、红消失。
    这和"把缺失记成通过"是同一个动作，只是换了 rc 号。

    分派判法（可机检）：域空时**再看输入源是否存在**
      存在且读得到 ⇒ rc=1（有东西可扫却扫出 0，是判据自己的问题）
      不存在/读不到 ⇒ rc=2（不是判据的问题）
    两种都要打印 `DOMAIN=0 SRC=<路径> SRC_EXISTS=yes|no`。
    """
    exists = bool(src_path) and os.path.exists(src_path)
    # ★★★ CTO chat-20261204-225637-c1821c §三 定稿：**凡「不可读/缺失」类结论必须带三样**
    #   ①对象路径 ②SRC_EXISTS=no ③**谁应当提供它**。
    #   第三样最容易漏，而它决定了"下一个人该找谁"——缺了它，下一个人只会来问我。
    who = who_provides(src_path)
    tag = "SRC=%s SRC_EXISTS=%s WHO_PROVIDES=%s" % (
        src_path or "<未给>", "yes" if exists else "no", who)
    if exists and readable:
        if not quiet:
            print("  ❌ 退化解：%s ｜输入在、却判出 0 ⇒ **判据自己该有域却没有** ⇒ rc=1" % tag)
        return 1
    if not quiet:
        print("  ⏸️ 不可判：%s ｜输入给不出 ⇒ rc=2（不是判据的问题）" % tag)
    return 2


# ★ 谁应当提供这个输入 —— 写死成表，不许"看情况"。
#   判据：路径前缀 → 责任席位（`<无法判定>` 是**合法值**：说明我确实不知道找谁，比编一个强）
_WHO = (
    ("data/task-registry", "编排器席（建单/追加台账）"),
    ("data/projects/", "项目 syseng（需求/追溯矩阵）"),
    ("data/qa/", "测试席（本人；注册表由 tools/regression-cases.py --build --out data/qa/regression-cases.json 生成，--build 默认 DRY-RUN 不写）"),
    ("reports/", "产出该报告的席位（见 reports 内 owner/署名）"),
    ("config/", "总裁裁定后同步（编制/规则类不随会话改）"),
    ("tools/", "测试席（判据件）；工具链件见 git log 作者"),
)


def who_provides(src_path: str | None) -> str:
    """缺失输入的责任方。取不到就明写 `<无法判定>`，**不许编一个**。"""
    if not src_path:
        return "<未给 SRC，无法判定>"
    rel = src_path.replace(os.path.sep, "/")
    for pre, who in _WHO:
        if pre in rel:
            return who
    return "<无法判定：路径不在责任表内，需先补表>"


def _src_line(src: str | None) -> str:
    """第 5 键：SRC=<绝对路径> ROWS=<行数> MTIME_NS=<纳秒> ｜不存在也照打，附 SRC_EXISTS=no。"""
    if not src:
        return "SRC=<UNSPECIFIED> ROWS=? MTIME_NS=? SRC_EXISTS=?"
    import os
    ap = os.path.realpath(os.path.expanduser(src))
    if not os.path.exists(ap):
        return "SRC=%s ROWS=0 MTIME_NS=0 SRC_EXISTS=no" % ap
    try:
        st = os.stat(ap)
        if os.path.isdir(ap):
            return "SRC=%s ROWS=? MTIME_NS=%d SRC_EXISTS=yes" % (ap, st.st_mtime_ns)
        with open(ap, "rb") as f:
            n = sum(1 for _ in f)
        return "SRC=%s ROWS=%d MTIME_NS=%d SRC_EXISTS=yes" % (ap, n, st.st_mtime_ns)
    except OSError:
        return "SRC=%s ROWS=? MTIME_NS=? SRC_EXISTS=no" % ap

# ★ 2026-12-04 21:4x（CTO/DP，测试席 7de293 纠了我一条口径，我接受并改）：
#   我此前反复说「空集不许绿 ⇒ rc=2」。这句**不合格**：它把两件事合并了。
#     ① 退化解：域该有东西、判据自己一条没判        ⇒ **rc=1**（可判的坏）
#     ② 不可判：输入源不存在/读不到/解析失败        ⇒ **rc=2**（我判不了）
#   合并的后果是洗白链：有人清空输入件 ⇒ 判据说「我判不了」⇒ 没人需要修、红消失。
#   ⇒ 域为空时再分派（可机检）：域空 且 输入源存在 ⇒ rc=1；域空 且 输入源不存在/读不到 ⇒ rc=2。
#     两种都打印 `DOMAIN=0 SRC=<路径> SRC_EXISTS=yes|no`。
#
# ★ 四层证据链（测试席三次实测定的，本契约采纳）：
#     注释写了 → 阶跑了 → **那格代码执行了** → 断言落在那格自己的码上
#   四层缺一层就是假绿。「跑过了」不等于「验到了」。
