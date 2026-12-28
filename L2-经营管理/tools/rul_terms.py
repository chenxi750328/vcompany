#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/rul_terms.py — 裁决卡「措辞判据」的唯一真源（TSK-DEL-0405 第三步）。

为什么要有这个文件（第 13 类：同一系统里两套质量实现）：
  判据方 serve.py::_rul_quality 认「不裁会怎样」「选完会发生什么」；
  产生方 tools/auto-president-todo.py 过去写「选完会发生：」⇒ 真卡整批不合格、全掉 incomplete。
  只要两处各自维护字符串，就一定会再分叉一次。（实测：只改 serve.py 一侧，president 20→10。）

本文件只放**常量与纯判据函数**，无副作用、无 IO：
  IMPACT_MARK            影响段必须出现的短语
  OPTION_OUTCOME_MARKS   选项 detail 认可的后缀短语（任一命中即可）
  OPTION_OUTCOME_RE      同上，正则形式（判据方沿用正则匹配口径）
  SIX_SECTIONS           裁决卡六段

调用方（务必只 import，不要复制字符串）：
  reviews-site/serve.py            → _rul_quality
  tools/auto-president-todo.py     → _align_judge_phrases
"""

# ---- 常量（改这里 = 改判据，别在调用方再写一份）----
IMPACT_MARK = "不裁会怎样"
OPTION_OUTCOME_MARKS = ("选完会发生什么", "会发生什么", "后果")
OPTION_OUTCOME_RE = "选完会发生什么|会发生什么|后果"
SIX_SECTIONS = ("【问题】", "【背景】", "【描述】", "【根因】", "【措施】", "【决策建议】")


# ---- 判据函数（纯函数，输入字符串，输出 bool / list）----
def impact_ok(text):
    """影响段是否写了「不裁会怎样」。"""
    return IMPACT_MARK in str(text or "")


def option_detail_ok(detail):
    """选项说明是否含「选完会发生什么 / 会发生什么 / 后果」（与 _rul_quality 原正则同义）。"""
    import re
    return bool(re.search(OPTION_OUTCOME_RE, str(detail or "")))


def six_sections_ok(blob):
    """六段是否齐全。"""
    b = str(blob or "")
    return all(s in b for s in SIX_SECTIONS)


def missing_six_sections(blob):
    """返回缺失的段名列表（空列表 = 齐全）。"""
    b = str(blob or "")
    return [s for s in SIX_SECTIONS if s not in b]
