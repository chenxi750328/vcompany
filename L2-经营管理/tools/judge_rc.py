#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据的 rc 语义声明（CTO chat-20261204-211849 第二点 → 通用三值表）。

★ 为什么要有这个件：
    红 = **我证明了它有问题** ｜ 不可判 = **我没能证明任何一边**
    ⇒ 两者结论方向相反，混用一个 rc 就互相伪装。rc=2 **不是中间态，是证据缺失态**；
      把它记绿 = 用沉默冒充结论（今天已有 4 处落到 rc=2：NOCALL 零输出｜空集/域空｜
      PUT 读不到｜不可归因）。

★ 为什么做成"调用"而不是"检查":
    扫散文的机检精度 ≈ 0（实测 71 件 0 命中｜6 件 6 假阳性｜我 3 条中 2 条假 = 67%）。
    ⇒ 契约必须落在**代码调用**上：件里 `from judge_rc import declare` + `declare(...)`，
      复核者读它第一行输出就知道这件的 rc 语义，不用猜。

用法（放在 report() 的最前面，**第一行输出**）：
    from judge_rc import declare
    declare(uses=(0, 1, 2), note="2=LimitAS 读不到/不可归因")
输出：
    RC_SEMANTICS=0通过|1证明坏|2证据缺失 ｜ USES=0,1,2 ｜ 2 意味着：LimitAS 读不到/不可归因
"""
from __future__ import annotations

MEANING = {0: "通过", 1: "证明坏", 2: "证据缺失"}


def declare(uses=(0, 1, 2), note=""):
    """打印本件的 rc 语义（第一行）。uses = 本件实际会返回的 rc 码集合。"""
    _u = sorted(set(int(x) for x in uses))
    for _c in _u:
        if _c not in MEANING:
            raise ValueError("rc=%r 不在三值表里（只允许 0/1/2）" % (_c,))
    line = "RC_SEMANTICS=%s ｜ USES=%s" % (
        "|".join("%d%s" % (k, MEANING[k]) for k in sorted(MEANING)),
        ",".join(str(x) for x in _u))
    if note:
        line += " ｜ 2 意味着：%s" % note
    print(line)
    return line
