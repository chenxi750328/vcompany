#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""台账字段类型规约（唯一实现）——陈方瑟 2026-11-27 全量抽查（1233 张卡）后立。

她查出来的不是一个 bug，是一个缺契约：acceptance_criteria / test_cases 在台账里 str 与 list 混存，
各入口各自假设 ⇒ 同一个字段，读侧当多条、写侧按字符拆。

实测证据（她给的报告 reports/evidence/台账类型污染抽查-陈方瑟-20261127T1527.md）：
  acceptance_criteria：str=1138（92%）／list=7   ⇒ AC 事实上就是 str，而 --acceptance-criteria 写 list，每用一次就改类型
  test_cases：str=24／list=248／缺=961
  已炸：TSK-DEL-0615（test_cases 变 100 个单字）；待炸 24 张 str 型，其中活卡 13 张

本模块口径（写死，不许各入口再假设）：
  acceptance_criteria  → **str**（换行分段）。消费方全是 str(...) 取值，list 会被渲染成 "['a']"。
  test_cases           → **list[str]**。消费方按条遍历；task-intent 读 str 时按「换行/分号」切分。
  as_list(v)           → 把任意形态归一成 list[str]，切分规则**与 task-intent 读侧一致**（换行与**半角**分号）。
  test_cases_ts        → **用例「定义」时刻**（建单/补录那一刻），不是自测时刻。
  cases_checked[].at   → **自测时刻**的真源。判「自测是否新鲜」一律读它，
                         ★ 禁止复用 test_cases_ts（陈方瑟 2026-11-28 观察：两者混读会把建单时刻读成核验时刻）。

★ 已知代价（B 方案，陈方瑟 2026-11-27 §7 要求写清）：
  写入侧**不再按全角「；」切条**。若建单人在 test_cases 里用全角「；」写 5 条，
  落库就是**1 条大字符串**（读侧 task-intent 也只当 1 条 —— 两侧一致，但「写了 5 条」的意图丢失）。
  ⇒ 建单/补录请用**换行或半角 ;** 分隔用例。要不要连全角一起切（会改 22 张卡 hash、逼已签卡重签）
    是 TSK-DEL-0617 的待裁项，不是本模块随意决定的。
"""
import re

# 2026-11-27（陈方瑟复核，14:5x 实测 22/23 张 str 型卡用全角「；」分条）：
# 上一版含全角「；」与读侧 task-intent.py:42 `re.split(r"\n|;", v)` **不一致** ⇒
# 归一前后「读到几条」会变（1 条 → 13 条），对已签卡等于未声明的语义改写 + 强制重签（实测 0379：4f844c9f→8440637f）。
# 现按「读侧不动」修：只认换行与半角分号，与 task-intent 完全一致。
# 全角「；」的统一（读侧也认）是另一件事，要一次性归一 + 重签，单独立卡 TSK-DEL-0617。
_SPLIT = re.compile(r"\n|;")


class FieldTypeError(ValueError):
    """字段类型不受支持（dict / 数字 / 其它对象）。陈方瑟 2026-11-27 15:42：
    dict 会被 str() 成 "{'a': 'T1 甲'}" 当用例收下 —— 不崩，但垃圾会进 counts/hash/cases_checked 下标，比崩溃难发现。"""


def non_str_items(v):
    """返回 list 里**非 str 元素**的下标（结构化用例 dict 等）。陈方瑟 2026-11-27 16:16：
    台账有 12 张卡 test_cases 含 dict 元素（49 条）—— 一次 --add-test-case 走「读全量→归一→写回」
    就把它们全 str() 成 repr（静默损坏，且 TC 参与 intent_hash ⇒ 双签连带作废）。"""
    if not isinstance(v, (list, tuple)):
        return []
    return [i for i, x in enumerate(v) if not isinstance(x, str)]


def as_list(v, strict=False):
    """任意形态 → list[str]（去空、保持顺序、不虚构内容）。

    strict=True：只接受 str / list / tuple / None，其余抛 FieldTypeError（test_cases 必须用严格模式）。
    """
    if isinstance(v, (dict, int, float, bool, set)):
        if strict:
            raise FieldTypeError(f"不支持的字段类型 {type(v).__name__}：只接受 str/list，"
                                 f"拒绝把 {repr(v)[:40]} 的 repr 当成内容收下")
        v = str(v)
    if v is None:
        return []
    if isinstance(v, (list, tuple)):
        # 2026-11-27（陈方瑟 16:16）：strict 原来是**字段级**的——只拦「整个字段是 dict/int」，
        # list 里的 dict 元素照样 str() 成 repr（12 张卡 49 条结构化用例会被拍平）。
        # 改成元素级：list 元素非 str 且 strict ⇒ raise。
        _bad = [i for i, x in enumerate(v) if not isinstance(x, str)]
        if _bad and strict:
            raise FieldTypeError(
                f"list 里有 {len(_bad)} 个非 str 元素（下标 {_bad[:5]}）——"
                f"结构化用例不得被 str() 拍平成 repr（会把原结构永久写丢）")
        out = []
        for x in v:
            s = str(x).strip()
            if s:
                out.append(s)
        return out
    s = str(v).strip()
    if not s:
        return []
    return [p.strip() for p in _SPLIT.split(s) if p.strip()]


def dedupe(seq):
    """保序去重（建单与补录必须同一口径 —— 陈方瑟 15:42 实测两入口对 "T1 甲;T1 甲" 结果不同）。"""
    out, seen = [], set()
    for x in seq:
        if x and x not in seen:
            seen.add(x)
            out.append(x)
    return out


def append_case(old, new):
    """向 test_cases 追加用例。返回 (新列表, 实际新增)。

    ★ 2026-11-27（陈方瑟 16:16 实测）：原来这里 as_list(old) 会把**历史结构化用例（dict 元素）**
    归一成 repr 再写回 —— 追加一条 = 把整张卡的结构化用例永久拍平（静默、且 TC 参与 intent_hash
    会连带作废双签）。现在：**原 list 原样保留**，只追加新的 str 用例；去重只对已存在的 str 生效。
    """
    if isinstance(old, (list, tuple)):
        cases = list(old)              # 保真：元素逐字不动（dict 也保留）
        _seen = {c for c in cases if isinstance(c, str)}
    else:
        cases = as_list(old, strict=True)
        _seen = set(cases)
    added = []
    for c in as_list(new, strict=True):
        if c and c not in _seen:
            _seen.add(c)
            cases.append(c)
            added.append(c)
    return cases, added


def append_ac(old, new):
    """向 acceptance_criteria 追加判据，**保持 str 类型**（老内容在前，新内容在后）。"""
    old_s = "" if old is None else str(old).strip()
    items = as_list(new)
    if not items:
        return old_s, []
    add = [x for x in items if x not in old_s]
    if not add:
        return old_s, []
    merged = (old_s + "\n" + "\n".join(add)).strip() if old_s else "\n".join(add)
    return merged, add
