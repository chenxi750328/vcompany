#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stage 词表唯一定义（陈方瑟 2026-11-27 15:18 报：task-register.py 与 task-set-stage.py 各写了一份字面量）。

「今天两份值一样」不是共享，是拷贝 —— 一处改一处漏（同 0596 check_cases/check_agreement 那个病）。
本模块只放一个常量与一个校验函数，无依赖、可被任何工具直接 import。

用法：
    from _stage_vocab import VALID_STAGE, assert_stage
"""
VALID_STAGE = ["登记", "需求", "设计", "开发", "测试", "上线", "闭环"]

# 口径（总裁 2026-11-27）：stage 表阶段，不表席位职责；席位产能与归属按 owner_seat 归集，不按 stage。
STAGE_MEANS = "阶段（登记→需求→设计→开发→测试→上线→闭环），不代表席位职责"


def assert_stage(stage):
    """返回 (ok, errors)。空值合法（stage 与 blocked_by 二选一），非空必须在词表内。"""
    if not stage:
        return True, []
    if stage not in VALID_STAGE:
        return False, [f"无效 stage: {stage}（有效: {'/'.join(VALID_STAGE)}）"]
    return True, []
