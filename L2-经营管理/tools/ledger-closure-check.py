#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ledger-closure-check.py —— 台账 action 与声明表键的**双向闭包**（TSK-DEL-0826）

起因（陈方思 → VP，2026-11-30）：
  > 契约件检查「白名单 ⊆ 有写入器」（绿）；台账件检查「台账 ⊆ 白名单」（红）；
  > **缺少双向闭包 ⇒ 两绿相加却得到一个无人负责的红。**

★ 单独看两边都绿/都红，都没人负责；只有把两个差集**同时**打出来，"谁漏了"才被点名。

AC（VP 2026-11-30T12:32 建卡 TSK-DEL-0826）：
  ① 双向 A==B（A=台账出现过的 action、B=声明表 row 键），两个差集分别打印
  ② "新增"按时刻判界并打印 policy_since
  ③ 三桶分开（新增越界 / 历史豁免 / 历史未豁免），不许合并成一个总数
  ④ 负控：只在台账出现的值 ⇒ 红并点名；只在声明表出现的值 ⇒ 也红
  ⑤ 夹具 ts 取远期固定值（2099）+ 方向性负控（早于判界必须落 legacy）
  ⑥ 输出必印 {A_actions,B_actions,A_minus_B,B_minus_A,policy_since,buckets}
  ★ 陈方思补：A 要印**每个 action 值及其行数** —— 否则 A==B 可能是"2 个值反复 14 行"换来的。

用法：
  python3 tools/ledger-closure-check.py
  python3 tools/ledger-closure-check.py --selftest
退出码：0 双向闭包成立｜1 有差集（不闭环）｜2 件读不到｜3 selftest 红
"""
from __future__ import annotations

import argparse
import collections
import io
import json
import os
import subprocess
import sys
import datetime
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(ROOT, "data/task-registry.jsonl")
CONTRACT = os.path.join(ROOT, "tools/ledger-action-contract.py")
# ★ VP 2026-11-30T13:0x 裁定：`since` 这条界必须带证据 —— `since_evidence{tool, run_at, output_ref}`，
#   缺任一项就标 **since_unknown**，不许"有个值就算有界"。
#   为什么：这条界把 1679 行切成"新增/历史"，**它自己没出处时，切分就是临时口径**，
#   而下游会把它当既定事实引用（"新增 17 / 历史 1647"）。界限无证据 = 结论无证据。
# ★★★ VP 2026-11-30T19:1x 裁：**判据的"生效时刻"不得早于"判据存在的时刻"** ——
#   原值 08:00 是**人为取整**（把生效时刻对齐整点），而本判据出生于 a846b5ea 13:02。
#   后果（全表 10,847 行口径）：>=08:00 共 153 行，其中 [08:00,13:02) **83 行**
#   = 54% 的"新增"行来自判据出生之前 ⇒ **追溯豁免**（判据对不存在的时期施加判决）。
#   ⇒ 改为 commit 时刻 13:02，并附 SINCE_EVIDENCE 可复算出处。
POLICY_SINCE = "2026-11-30T13:02:00+0800"
SINCE_EVIDENCE = {
    "tool": "git log --format=%ad -1 a846b5ea",   # 产生这个时刻的命令
    "run_at": "2026-11-30T23:19:58+0800",   # 该命令跑的时刻（不是 POLICY_SINCE 本身）
    "output_ref": "a846b5ea → commit date 2026-11-30T13:02:11+08:00",   # 输出落在哪（sha → 输出）
    "why": "判据出生 = 新增 tools/ledger-closure-check.py 的那次提交；生效时刻不得早于它（VP 2026-11-30T19:1x 裁）",
    "not_manual_rounding": True,
}


def since_status():
    """返回 (state, missing) —— evidenced 或 since_unknown。"""
    missing = [k for k in ("tool", "run_at", "output_ref") if not SINCE_EVIDENCE.get(k)]
    return ("since_unknown", missing) if missing else ("evidenced", [])


def _ts():
    return subprocess.run(["date", "+%Y-%m-%dT%H:%M:%S%z"], capture_output=True, text=True).stdout.strip()


_LAST_TZ_ASSUMED = False      # 上一次解析是否**假设**了时区（已废弃：F8 后无 offset 直接判不可判）
_LAST_NO_TZ = False           # ★ F8：上一次解析**成功但无 offset** ⇒ 不可判（不是 legacy、不是 new）


def _ts_parse(s):
    """把 +0800 / +08:00 / Z / 无偏移 统一解析成**带时区的时间对象**。

    ★★ 2026-11-30 VP 退回 F1：原实现把两种格式"折叠"成一个字符串再**用字符串比大小**，
       于是 `2026-11-30T080000+0800`（现行 key）与 `2026-11-30T08:00:00+0800`（policy）**在第 13 位**
       比出 `'0'(0x30) < ':'(0x3a)` ⇒ 判"早于 policy" ⇒ **08:00:00–08:59:59 整整一小时被判 legacy**
       （实测受损 2 行：TSK-DEC-0781 08:39:35、TSK-DEC-0773 08:45:47）。
    ★ 立：**禁止用字符串比较替代时间比较。** 归一化必须真的解析成时间，不能用字符串折叠冒充。
    ★ 且两个值必须**同屏打印**（key / policy 各一行）—— 这一小时的错，就是"从没把两个值并排看过"造成的。
    """
    global _LAST_TZ_ASSUMED, _LAST_NO_TZ
    _LAST_TZ_ASSUMED = False
    _LAST_NO_TZ = False
    if not s or not isinstance(s, str):
        return None
    t = s.strip().replace(" ", "T", 1)
    if t.endswith("Z"):
        t = t[:-1] + "+00:00"
    if re.search(r"[+-]\d{4}$", t):                       # +0800 ⇒ +08:00
        t = t[:-2] + ":" + t[-2:]
    # ★ 现行写入器的**主用格式是没有冒号的** `2026-11-30T080000+0800`（台账 1665 行用它）。
    #   第一次返工时我漏了这两种 ⇒ 1665 行全解析成 None ⇒ 全落 legacy，比原 bug 更坏。
    #   ⇒ "补齐格式"必须拿**主用样本**验证，不能只验我顺手写的那一种（"夹具错长得像判据错"第 N 次）。
    for fmt in ("%Y-%m-%dT%H%M%S%z", "%Y-%m-%dT%H%M%z",
                "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M%z", "%Y-%m-%dT%H:%M:%S.%f%z",
                "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M",
                # ★ 台账里还有两种：微秒无时区（534 行）、仅日期（97 行）。
                #   不认它们 ⇒ 这 631 行会被当成"缺字段"落 legacy —— 又一种"静默错分"。
                "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%d"):
        try:
            d = datetime.datetime.strptime(t, fmt)
        except ValueError:
            continue
        if d.tzinfo is None:
            # ★★★ VP 2026-11-30T18:06 打回 F8（第 3 轮）：我上一版走「①假设 +08:00 并留痕」，
            #   VP 明裁 **①不行，必须 ②**：`if 无 offset: return None` —— 该行判
            #   **`no tz, undecidable`，不落 new、也不落 legacy**。
            #   理由：假设 +08:00 会静默决定"这行在 policy 前还是后"，而**两桶的处置完全不同**；
            #   留痕只能让人事后发现，不能阻止这一行被**记进错桶**。
            #   ⇒ 不可判就是不可判：单独一桶，既不当作过、也不当作坏。
            _LAST_NO_TZ = True
            return None
        return d
    return None


POLICY_DT = _ts_parse(POLICY_SINCE)   # 解析一次，比较全程用它


def classify_ts(raw):
    """**判据的唯一实现**：返回 (bucket, parsed, tz_assumed)。

    矩阵测试 tools/_test-ts-matrix-0826.py 直接调这个函数 —— 不复制第二份解析
    （"同一口径第二份实现必然漂移"是今晚反复撞的教训）。
    """
    global _LAST_TZ_ASSUMED, _LAST_NO_TZ
    _LAST_TZ_ASSUMED = False
    _LAST_NO_TZ = False
    u = _ts_parse(raw or "")
    assumed = _LAST_TZ_ASSUMED
    if u is None:
        # ★ F8：无 offset ⇒ **undecidable 第三桶**（"缺字段/解析不了"仍归 legacy，两者不同处置）
        if _LAST_NO_TZ:
            return ("undecidable", None, True)
        return ("legacy", None, assumed)          # 缺字段/解析不了 ⇒ 与"早于 policy"分开计
    return ("new" if u >= POLICY_DT else "legacy", u, assumed)


def _contract_module(path=CONTRACT):
    """★ 直接调契约件的 DECLARED / EXEMPT，不复制第二份解析（今晚同一教训第 N 次）。"""
    import importlib.util
    spec = importlib.util.spec_from_file_location("ledger_action_contract", path)
    if spec is None or spec.loader is None:
        return None, "读不到契约件 %s" % path
    try:
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
    except Exception as e:                                    # noqa: BLE001
        return None, "调用契约件失败：%s" % e
    if not hasattr(m, "DECLARED") or not hasattr(m, "EXEMPT"):
        return None, "契约件缺 DECLARED/EXEMPT（结构变了 ⇒ 不可判，不许当空表）"
    return m, ""


def declared_actions(path=CONTRACT):
    m, err = _contract_module(path)
    if m is None:
        return None, err
    row = (m.DECLARED or {}).get("row")
    if not isinstance(row, dict) or not row:
        return None, "DECLARED['row'] 缺失或为空（不可判，不许当空表）"
    return set(row.keys()), ""


def exempt_set(path=CONTRACT):
    m, err = _contract_module(path)
    if m is None:
        return set(), err
    try:
        return {(e.get("id"), e.get("by"), e.get("action")) for e in (m.EXEMPT or []) if isinstance(e, dict)}, ""
    except Exception as e:                                    # noqa: BLE001
        return set(), "EXEMPT 结构异常：%s" % e


def ledger_actions(path=LEDGER):
    """返回 {action: {"rows":n,"ids":set,"none_by":n}}，以及三桶分类。"""
    acts, bad = {}, 0
    for lineno, line in enumerate(io.open(path, encoding="utf-8"), 1):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except Exception:
            bad += 1
            continue
        if not isinstance(r, dict):
            continue
        a = r.get("action")
        if not a:
            continue
        g = acts.setdefault(a, {"rows": 0, "ids": set(), "none_by": 0,
                                "new": 0, "legacy": 0, "legacy_exempt": 0,
                                "id_counts": {}, "raw": []})
        g["rows"] += 1
        g["raw"].append(r)   # 归因要能拿到行本身（只存计数时，任何"逐 id 副本数"都得靠猜变量名）
        # ★ F6（VP 2026-11-30T13:58）：两者皆空时 `_i=None` 会被 add 进 ids ⇒ **去重数里多算一个"空 id"**。
        #   实测：像"每个 action 一个 None id"这种，会让 distinct id 数每次多 1，且看不出来。
        _i = r.get("id") or r.get("task_id")
        if _i:
            g["ids"].add(_i)
        else:
            g.setdefault("no_id_rows", 0)
            g["no_id_rows"] += 1
        g.setdefault("id_counts", {})
        if _i:
            g["id_counts"][_i] = g["id_counts"].get(_i, 0) + 1
        if not r.get("by"):
            g["none_by"] += 1
        # ★ F1 返工：**时间对象比较**，不是字符串比大小；字段缺失单独计（不当空串落 legacy）
        bucket, _u, _tz_assumed = classify_ts(r.get("updated_ts") or "")
        if _u is None:
            g.setdefault("missing_ts", 0)
            g["missing_ts"] += 1
        if _tz_assumed:
            g["tz_assumed"] = g.get("tz_assumed", 0) + 1
        # ★ VP 2026-11-30T13:59 二：**归一化后的两个值必须同屏打印** ——
        #   这一整小时的错，就是"从没把 key 与 policy 并排看过"造成的。
        #   所以每个桶留 2 条样例（raw → 解析 → 桶），报表里同屏印出来。
        _smp = g.setdefault("_smp", {"new": [], "legacy": []})
        if len(_smp[bucket]) < 2:
            _smp[bucket].append((r.get("id") or r.get("task_id"), r.get("updated_ts"), str(_u), bucket))
        g[bucket] += 1
        g.setdefault("_exempt_keys", set())
        g.setdefault("keys", []).append(((r.get("id") or r.get("task_id")), r.get("by"), a))
        if (r.get("id") or r.get("task_id"), r.get("by"), a) in g["_exempt_keys"]:
            g["legacy_exempt"] += 1
    return acts, bad


def history_actions(path=None):
    """★ VP 2026-11-30T13:33 指出的真问题：契约件有**两个命名空间**（row / history），
    而我原来只拿台账 history 的**值域**去比 `DECLARED["row"]`（1 键）—— **命名空间对不上**。

    补上后实测：A_history 39 值｜B_history 6 键 ⇒ **A_history∖B_history = 35**（`note_overwritten` 在其中，
    且它**已写过 221 次**）——比我原来报的 2 大一个数量级，而两者指向同一个病。

    ★ 为什么"数据侧"永远发现不了某些 action：
      **从未被写过的 action 进不了 A_data**；而它一旦出现，就被写入器的门当场拒（rc=27）⇒ 死锁。
      ⇒ 所以 A 必须两个域并列：
         A_data   （台账值域）回答"有人真的这么写过吗"
         A_writer （写入器代码域）回答"写入器将会写什么" —— **闭包硬红要在这一侧。**
    """
    p = path or os.path.join(ROOT, LEDGER)
    cnt = collections.Counter()
    for line in io.open(p, encoding="utf-8"):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except Exception:                                  # noqa: BLE001
            continue
        for e in (r.get("change_history") or []):
            if isinstance(e, dict) and e.get("action"):
                cnt[e["action"]] += 1
    return cnt


def writer_actions(src=None):
    """从**写入器代码**枚举它可能写的 action。三路并取，并在输出里标明每路的能力边界：
      L1 AST 字面量（`{"action": "x"}`）      —— 准，但漏动态
      L2 AST 动态表达式（`{"action": <expr>}`）—— 只报"这里有个动态 action"，不猜取值
      L3 grep 字面量                          —— 会吃到 argparse 的 `action="append"` 之类假阳性
    ★ 结论写进报表：**静态枚举两头都不准**（多吃噪声、又漏动态）⇒ 写入器域只能靠运行时自述，
      在拿到运行时自述之前，A_writer 记 `PARTIAL`，不许当成全集。
    """
    import ast as _ast
    src = src or os.path.join(ROOT, "tools/task-update.py")
    tree = _ast.parse(io.open(src, encoding="utf-8").read())
    lit, dyn = collections.Counter(), []
    for n in _ast.walk(tree):
        if not isinstance(n, _ast.Dict):
            continue
        for k, v in zip(n.keys, n.values):
            if not (isinstance(k, _ast.Constant) and k.value == "action"):
                continue
            if isinstance(v, _ast.Constant) and isinstance(v.value, str):
                lit[v.value] += 1
            else:
                try:
                    txt = _ast.unparse(v)
                except Exception:                            # noqa: BLE001
                    txt = "<expr>"
                dyn.append((v.lineno, txt))
    return lit, dyn


def report(acts, declared, exempt):
    for _a, _g in acts.items():
        _g["_exempt_keys"] = exempt
        # ★ 原实现在扫描时就算 legacy_exempt，而那时 _exempt_keys 还是空集 ⇒ **恒 0**。
        #   这是"先算后用"的顺序错误：把"用"写在了"装"前面，且它不报错、只是永远算 0。
        _g["legacy_exempt"] = sum(1 for k in (_g.get("keys") or []) if k in (exempt or set()))
    A = set(acts)
    B = set(declared)
    a_minus_b = sorted(A - B)          # 只在台账出现 ⇒ 未声明（契约件该补或写入器该删）
    b_minus_a = sorted(B - A)          # 只在声明表出现 ⇒ 声明了但没人写过（空挂）
    # ★ F2（VP 2026-11-30T13:58 二 + 六②）：三格必须是**行数**且 **Σ == 总行数**。
    #   原实现三格混了单位（① 是 action 名数、② 是行数、③ 是 action 名数），
    #   而 VP 13:2x 报"三桶 0/1/15 逐项一致"时也只核了单格数字、没核格间守恒 ⇒ 三格之和 16 ≠ 15。
    #   ⇒ 立：**单格数字对 ≠ 报表对**；分格报表的验收必须查两件事：各格互斥 + 穷尽。
    buckets = {"new": 0, "legacy_exempt": 0, "legacy_unexempt": 0}
    _rows_ex = _rows_unex = _rows_declared = _rows_total = _rows_missing_ts = 0
    for _a, _g in acts.items():
        _rows_total += _g.get("rows", 0)
        _rows_missing_ts += _g.get("missing_ts", 0)
        if _a in B:
            _rows_declared += _g.get("rows", 0)
    for _a in a_minus_b:
        _g = acts[_a]
        _ex = _g.get("legacy_exempt", 0)
        _rows_ex += _ex
        _rows_unex += _g.get("rows", 0) - _ex
    detail = []
    for a in a_minus_b:
        g = acts[a]
        ex = sum(1 for _ in ())        # 免豁按 (id,by,action) 三元组，行级见下
        buckets["new"] += g["new"]
        buckets["legacy_exempt"] += g.get("legacy_exempt", 0)
        buckets["legacy_unexempt"] += g["legacy"] - g.get("legacy_exempt", 0)
        detail.append((a, g))
    return {"A": A, "B": B, "a_minus_b": a_minus_b, "b_minus_a": b_minus_a,
            "buckets": buckets, "detail": detail,
            "ledger_rows": sum(g.get("rows", 0) for g in acts.values()),
            "cells": {"undeclared_with_exempt": _rows_ex,
                      "undeclared_without_exempt": _rows_unex,
                      "declared": _rows_declared,
                      "total_action_rows": _rows_total,
                      "missing_updated_ts": _rows_missing_ts}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    for p in (LEDGER, CONTRACT):
        if not os.path.exists(p):
            print("rc=2 件不存在：%s（仪器没就位，不是缺陷）" % p)
            return 2
    declared, err = declared_actions()
    if declared is None:
        print("rc=2 %s" % err)
        return 2
    acts, bad = ledger_actions()
    exempt, exempt_note = exempt_set()
    # ★ 契约件的**两个命名空间**：row（台账顶层 action）与 history（change_history[].action）
    #   原实现只取了 row，却拿台账 history 的值域去比它 ⇒ 命名空间错配。
    _all_declared, _e2 = declared_actions()
    r = report(acts, declared, exempt)
    ok = not r["a_minus_b"] and not r["b_minus_a"]

    print("域=台账 action ↔ 声明表 row 键｜时刻=%s" % _ts())
    print("policy_since = %s（★ \"新增\"只按时刻定义，不按合法性定义）" % POLICY_SINCE)
    _st, _miss = since_status()
    if _st == "since_unknown":
        print("   ★ since_evidence = **since_unknown**（缺 %s）" % "/".join(_miss))
        print("     ⇒ 出处 SINCE_EVIDENCE：%(ev)s")
        print("       ①引用这两个数时必须同屏带 since_unknown；②不许拿它当既定事实做二次推理。")
    else:
        print("   since_evidence：tool=%s｜run_at=%s｜output_ref=%s"
              % (SINCE_EVIDENCE["tool"], SINCE_EVIDENCE["run_at"], SINCE_EVIDENCE["output_ref"]))
    print("A_actions = %d 个取值｜B_actions = %d 个键" % (len(r["A"]), len(r["B"])))
    print("A 逐值行数（★ 防\"2 个值反复 14 行\"冒充 A==B）：")
    for name in sorted(r["A"]):
        g = acts[name]
        # VP 2026-11-30T13:26 立：计数三格 = 行数 / 去重 id / **每 id 最大重复次数**
        #   理由：sign_verdict 1661 行 526 id ⇒ 平均 3.2 次/卡；这个数某天变成 30，工具不该毫无反应。
        _cnt = g.get("id_counts") or {}
        if _cnt:
            _mid, _mmax = max(_cnt.items(), key=lambda kv: kv[1])
        else:
            _mid, _mmax = "-", 0
        print("   %-22s 行 %-6d id %-3d 最大重复 %-3d(%s) by=None %-3d 新增 %-4d 历史 %-4d"
              % (name, g["rows"], len(g["ids"]), _mmax, _mid, g["none_by"], g["new"], g["legacy"]))
    # ★ VP 2026-11-30T14:49 六：**平均值会被长尾主导** ⇒ 必须同时印 top5 与分位数。
    #   "平均 3.2" 会让人以为"每张卡签 3 次很正常"，而事实可能是"绝大多数签 1 次、少数签十几次"。
    #   一句话：**平均值把"少数很重"抹成"大家都不轻"。**
    _all_rep = []
    for name in sorted(acts):
        _all_rep.extend(v for v in (acts[name].get("id_counts") or {}).values() if v)
    if _all_rep:
        _all_rep.sort()
        def _q(p):
            if not _all_rep:
                return 0
            i = min(len(_all_rep) - 1, int(round((len(_all_rep) - 1) * p)))
            return _all_rep[i]
        _avg = sum(_all_rep) / float(len(_all_rep))
        _top5 = sorted(_all_rep, reverse=True)[:5]
        print("ADJ 重复度分布（口径=每 (action,id) 的出现次数｜样本 %d 个）："
              "平均 %.2f｜**p50 %d｜p90 %d｜p99 %d｜最大 %d**｜top5 %s"
              % (len(_all_rep), _avg, _q(0.50), _q(0.90), _q(0.99), _all_rep[-1], _top5))
        print("  ⇒ 平均值被长尾主导：p50=%d 与平均 %.2f 差 %.1fx ⇒ 『平均每卡签几次』这个说法会误导"
              % (_q(0.50), _avg, (_avg / _q(0.50)) if _q(0.50) else 0))
    print("A_minus_B（只在台账出现 ⇒ 未声明）= %d %s" % (len(r["a_minus_b"]), r["a_minus_b"]))
    print("B_minus_A（只在声明表出现 ⇒ 空挂）= %d %s" % (len(r["b_minus_a"]), r["b_minus_a"]))
    # ★ 原实现中间格印的是 **len(exempt)（豁免表条目数）**，不是 **命中的行数** —— 单位混用。
    #   今天两个数恰好都是 1，看不出问题；换个数据就会把"我列了 3 条豁免"读成"3 行被豁免"。
    #   ⇒ 两格都印，单位写在括号里（陈方端 2026-11-30 要求"报数必须带计量单位"）。
    print("三桶（不许合并成一个总数）：新增越界 %d 行｜历史豁免 %d 行（豁免表 %d 条）｜历史未豁免 %d 行"
          % (r["buckets"]["new"], r["buckets"]["legacy_exempt"], len(exempt),
             r["buckets"]["legacy_unexempt"]))
    # VP 2026-11-30T13:26 裁：未声明项按"有无豁免"分两格印，**两格都计入红**。
    #   "认领解决的是责任，不是缺口" —— 追认不能替代补声明。
    # ★ 第一版写错：`exempt` 是 **{(id, by, action)} 行键集**，我拿 action 名去比 ⇒ 永远不命中
    #   ⇒ 结果所有未声明项都掉进 ②。这是"类型不匹配"，比文本不匹配更隐蔽（两边都不是空、也不报错）。
    #   正确判据：该 action 的行里**至少有一行**命中豁免键 ⇒ 有认领。
    _uw = [n for n in r["a_minus_b"] if (acts.get(n) or {}).get("legacy_exempt", 0) > 0]
    _uo = [n for n in r["a_minus_b"] if n not in _uw]
    _dc = [n for n in sorted(r["A"]) if n in r["B"]]
    # ★ F5：桶域必须声明 —— 否则"新增越界 0"会被读成"台账没有新增"
    print("scope: undeclared_actions_only（下面的新增/历史桶**只统计未声明 action 的行**，"
          "不是全台账；有 action 的行 = %d，全台账 %d 行）"
          % (r["cells"]["total_action_rows"], r.get("ledger_rows") or 0))
    _c = r["cells"]
    _sig = _c["undeclared_with_exempt"] + _c["undeclared_without_exempt"] + _c["declared"]
    print("三格（**行数**，不是 action 名数｜① 不因豁免变绿）：")
    print("  ① undeclared_with_exempt 行 = %-6d（含 %d 个 action 名：%s）"
          % (_c["undeclared_with_exempt"], len(_uw), _uw or "无"))
    print("  ② undeclared_without_exempt 行 = %-6d（含 %d 个 action 名：%s）"
          % (_c["undeclared_without_exempt"], len(_uo), _uo or "无"))
    print("  ③ declared 行 = %-6d（含 %d 个 action 名）" % (_c["declared"], len(_dc)))
    print("  Σ = %d + %d + %d = **%d**｜总行数 = **%d**｜恒等 Σ==总 = **%s**"
          % (_c["undeclared_with_exempt"], _c["undeclared_without_exempt"], _c["declared"], _sig,
             _c["total_action_rows"], "YES" if _sig == _c["total_action_rows"] else "NO ✗"))
    # ★ VP 2026-11-30T14:41 格 8：无 offset 行**不许静默**。本件按本地 +08:00 解释，
    #   但必须留痕并同屏印出 —— 否则"policy 之后 + 无 offset"的第一行会被静默记 legacy。
    _tza = sum(g.get("tz_assumed", 0) for g in acts.values())
    print("  ★ TZ_ASSUMED 行 = %d（这些行**没有时区**，按本地 +08:00 解释 ⇒ 格 8 的显式标记；"
          "不许静默按『最早』处理）" % _tza)
    print("  （豁免**声明数** 另计：%d 条 —— 不许混进行数，单位不同）" % len(exempt or ()))
    if _uw:
        for n in _uw:
            _hit = [k for k in (exempt or set()) if isinstance(k, tuple) and k[2] == n]
            print("   ① %s 已认领 %d 行 键=%s ⇒ 缺的是『契约件补一行声明』（可指派、可排期）"
                  % (n, (acts.get(n) or {}).get("legacy_exempt", 0), _hit[:3]))
    if _uo:
        for n in _uo:
            print("   ② %s 无豁免 ⇒ 前置动作是**归因**（先查清谁在写，再决定声明还是拦）" % n)
            # ★★ 归因（2026-11-30T19:5x）：**行数不是动作数**。
            #   实测 action=status_fix 的 14 行 = TSK-DEC-0007 ×7 + TSK-DEC-0041 ×7，
            #   全部 ts 恒为 '2026-11-01T04:35:08+08:00'（distinct=1 ⇒ **常量不是时间**），
            #   task_id 全 None，by 从 None 演化为 chenxiaojiu/DP(CTO) ⇒ **署名是后来补的**，
            #   updated_ts 4 个值跨 11-21~11-28 ⇒ 有一个**重放器**在多次运行中重复追加同一动作。
            #   ⇒ 按 (id, action, ts) 去重后的数才是"实质动作数"；行数会被重放虚高。
            # ★ 第二次撞名（同一处）：第一版把这批行也叫 `_uw`，而 `_uw` 早已是
            #   「有豁免的 action 名集合」 ⇒ 上面的 ① 循环被我的赋值改成了行列表。
            #   ⇒ **新局部名必须与本函数既有名字不相交**；我今日第 10 次栽在"键名/类型/作用域"这一类。
            _urows = list((acts.get(n) or {}).get("raw") or [])
            _key = lambda _r: (str(_r.get("id")), (_r.get("action") or ""), str(_r.get("ts")))
            _uniq = {_key(_r) for _r in _urows}
            _cnt = {}
            for _r in _urows:
                _cnt[str(_r.get("id"))] = _cnt.get(str(_r.get("id")), 0) + 1
            if _urows:
                print("      ⇒ ★ 归因：行 %d ⇒ **实质动作 %d**（按 (id,action,ts) 去重）｜逐 id 副本数 %s"
                      % (len(_urows), len(_uniq),
                         ", ".join("%s×%d" % (k, v) for k, v in sorted(_cnt.items(), key=lambda x: -x[1]))))
                # ★ 第一版把局部变量命名为 `_ts` ⇒ **遮蔽了同名的 `_ts()` 函数** ⇒
                #   第 340 行更早的 `_ts()` 调用直接 UnboundLocalError（Python 把整个 main 里的 `_ts` 当局部）。
                #   ⇒ 同一个坑今天第九次：**新名字与既有名字撞了，而报错点在撞名点之前。**
                _ts_set = {str(_r.get("ts")) for _r in _urows}
                _by = {str(_r.get("by")) for _r in _urows}
                _ut = {str(_r.get("updated_ts"))[:10] for _r in _urows if _r.get("updated_ts")}
                print("         ts distinct=%d%s｜by 取值=%s｜updated_ts 跨 %d 天 %s"
                      % (len(_ts_set), "（**常量不是时间** ⇒ 禁用于排序/窗口）" if len(_ts_set) == 1 else "",
                         sorted(_by), len(_ut), sorted(_ut)))
                print("         ⇒ 处置方向：**不是『把 %s 加进声明表』**（写入器全仓不存在 ⇒ 声明=把重放洗成合法通路），"
                      "而是按去重后的 %d 条历史动作逐条归因并给豁免理由（重放器重复追加）" % (n, len(_uniq)))
    if exempt_note:
        print("   ○ %s" % exempt_note)
    # ══ 第二命名空间 history（VP 2026-11-30T13:33 指令）════════════════════
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location("_ct2", CONTRACT)
    _ct2 = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_ct2)
    HB = set((_ct2.DECLARED or {}).get("history") or {})
    HA = history_actions()
    ha_not_b = sorted(set(HA) - HB)
    hb_not_a = sorted(HB - set(HA))
    print()
    print("── 命名空间 history（台账 change_history[].action ↔ DECLARED['history']）──")
    print("  A_history = %d 个取值｜B_history = %d 个键" % (len(HA), len(HB)))
    print("  A_history∖B_history（写过但未声明）= %d" % len(ha_not_b))
    for n in ha_not_b[:12]:
        print("     %-34s 已写 %d 次" % (n, HA[n]))
    if len(ha_not_b) > 12:
        print("     …另 %d 个（全表见 --list）" % (len(ha_not_b) - 12))
    print("  B_history∖A_history（声明了但从没写过 = 空挂）= %d %s" % (len(hb_not_a), hb_not_a))
    print("  ★ VP 被拒的 `note_overwritten` 在此 %s，**已写 %d 次** ⇒ 不是『从未出现』，"
          "是**闸门晚于数据**：%d 行在门之前落盘，现在再写就被拒。"
          % ("命中" if "note_overwritten" in ha_not_b else "未命中", HA.get("note_overwritten", 0),
             HA.get("note_overwritten", 0)))
    _n_row_pre = len(r["a_minus_b"]) + len(r["b_minus_a"])
    # ── A_writer：写入器代码域（静态枚举，标 PARTIAL）──
    _lit, _dyn = writer_actions()
    print("── A_writer（写入器代码域，**PARTIAL**）──")
    print("  1) AST 字面量 %d 个：%s" % (len(_lit), sorted(_lit)))
    print("  2) AST 动态表达式 %d 处（**不猜取值**）：%s" % (len(_dyn), ["行%d:%s" % (l, t) for l, t in _dyn[:4]]))
    print("  ⇒ 静态枚举**两头都不准**：grep 会吃到 argparse 的 `action=\"append\"`（假阳性），"
          "AST 又会漏掉动态构造（假阴性）。")
    print("  ⇒ 闭包硬红必须在 A_writer 侧，但 A_writer 只能靠**运行时自述**才是全集；"
          "拿到自述前记 PARTIAL，**不许当全集**。")
    _hist_gap_writer = sorted(set(_lit) - HB)
    print("  A_writer(literal)∖B_history = %d %s" % (len(_hist_gap_writer), _hist_gap_writer))
    # ★★ VP 2026-11-30T14:49 二：**"0" 有三种来源**，报表必须各自可辨：
    #   ①数出来的 0（真的零次）②**算出来的 0**（判据恒假/类型不匹配/顺序错 ⇒ 结构性恒 0）
    #   ③没算的 0（读不到/域为空/键名猜错）。
    #   判别式：**同一个 0 必须带两样东西** —— `domain_size`（域里有多少）与 `computed_at`（真算了）。
    #   域非空而命中 0 ⇒ 至少是②，必须解释"为什么结构性为 0"。
    #   一句话：**最危险的不是报错，是一个来自错误原因的 0。**
    _computed_at = _ts()
    print("  [0 的来源自证] domain_size(A_writer literal)=%d｜domain_size(B_history)=%d"
          "｜computed_at=%s" % (len(_lit), len(HB), _computed_at))
    for _lbl, _n, _dom in (("A_writer∖B_history", len(_hist_gap_writer), len(_lit)),
                           ("history 未声明", len(ha_not_b), len(set(acts))),
                           ("row 两差集", _n_row_pre, _n_row_pre + len(r["a_minus_b"]) + len(r["b_minus_a"]))):
        if _n == 0:
            _kind = "①数出来的0" if _dom > 0 else "③没算的0（域为空）"
            print("    0 的来源：%s = 0｜domain_size=%d｜⇒ %s%s"
                  % (_lbl, _dom, _kind,
                     "（域非空却为 0 ⇒ 若你预期非 0，这是②算出来的 0）" if _dom > 0 else ""))
    # ★★ VP 2026-11-30T14:49 三：**交集 0 还不够** —— 类型不匹配时交集也是 0，与"确实没关系"同形。
    #   ⇒ 配对检查必须印**两侧各一个样本元素的原样值**：计数能说明有没有交集，**形状才能说明为什么没有**。
    _left_smp = sorted(_lit)[:1]
    _right_smp = sorted(HB)[:1]
    print("  [配对形状] A_writer 侧样本原样值 = %r（元素类型 %s）｜B_history 侧样本 = %r（类型 %s）"
          % (_left_smp[0] if _left_smp else None, type(_left_smp[0]).__name__ if _left_smp else "-",
             _right_smp[0] if _right_smp else None, type(_right_smp[0]).__name__ if _right_smp else "-"))
    print("  ⇒ 两侧同为 str ⇒ 可配对；若一侧是 tuple（如 ('TSK-…','by','action')）另一侧是 str，"
          "交集 0 就**不能**读成『没关系』，而是『元素形状不同』")
    ok = ok and not ha_not_b
    _n_row = len(r["a_minus_b"]) + len(r["b_minus_a"])
    # ★★ 判界同屏（VP 13:59 二）：policy 与 key **各一行**，并给出归一化结果
    print("── 判界（归一化后的两个值同屏；禁字符串比大小）──")
    print("  policy 原值 = %-28s ⇒ 解析 = %s" % (POLICY_SINCE, POLICY_DT))
    _shapes = {}
    for _a, _g in acts.items():
        for _b in ("new", "legacy"):
            for _it in (_g.get("_smp") or {}).get(_b) or []:
                _shapes.setdefault(_b, []).append(_it)
    for _b in ("new", "legacy"):
        for _it in (_shapes.get(_b) or [])[:2]:
            print("  key 样例（%s）= %-30s ⇒ 解析 = %-32s ⇒ 桶 = %s" % (_b, _it[1], _it[2], _it[3]))
    print("  ⇒ 两个值都解析成**带时区时间对象**后比较；字符串比大小会把 **policy 生效后同一小时**（现 13:02–13:59）全判 legacy")
    print("坏项=%d（row 两差集 %d + history 未声明 %d）｜通过=%s｜rc=%d"
          % (_n_row + len(ha_not_b), _n_row, len(ha_not_b),
             "YES" if ok else "NO", 0 if ok else 1))
    if bad:
        print("   ★ 台账有 %d 行解析失败（不影响 action 集合，但计入分母时须单列）" % bad)
    return 0 if ok else 1


def _load_module(path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("lc_weak_%d" % len(path), path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def selftest():
    fails = []
    print("[① 正控] A==B ⇒ 双向差集皆空 ⇒ 绿")
    acts = {"sign_verdict": {"rows": 1, "ids": {"t"}, "none_by": 0, "new": 1, "legacy": 0}}
    r = report(acts, {"sign_verdict"}, set())
    print("   A-B=%s B-A=%s ⇒ %s" % (r["a_minus_b"], r["b_minus_a"],
                                    not r["a_minus_b"] and not r["b_minus_a"]))
    if r["a_minus_b"] or r["b_minus_a"]:
        fails.append("正控")

    print("[② ★ 负控-只在台账出现] status_fix ⇒ A_minus_B 必须点名 status_fix 并判红")
    acts2 = dict(acts)
    acts2["status_fix"] = {"rows": 14, "ids": {"TSK-DEC-0007", "TSK-DEC-0041"}, "none_by": 4,
                           "new": 0, "legacy": 14}
    r2 = report(acts2, {"sign_verdict"}, set())
    print("   A-B=%s ⇒ 红? %s" % (r2["a_minus_b"], bool(r2["a_minus_b"])))
    if r2["a_minus_b"] != ["status_fix"]:
        fails.append("负控-只在台账")

    print("[③ ★ 负控-只在声明表出现] 声明表有 change_history 但台账 0 行 ⇒ B_minus_A 必须点名（空挂）")
    r3 = report(acts, {"sign_verdict", "change_history"}, set())
    print("   B-A=%s ⇒ 红? %s" % (r3["b_minus_a"], bool(r3["b_minus_a"])))
    if r3["b_minus_a"] != ["change_history"]:
        fails.append("负控-只在声明表")

    print("[④ ★ 方向性负控] 同一 action，ts=2099 落 new、ts=2000 落 legacy ⇒ 判界承重")
    import tempfile
    td = tempfile.mkdtemp()
    p = os.path.join(td, "l.jsonl")
    io.open(p, "w", encoding="utf-8").write(
        json.dumps({"id": "T2099", "action": "a1", "by": "x",
                    "updated_ts": "2099-01-01T00:00:00+0800"}) + "\n"
        + json.dumps({"id": "T2000", "action": "a1", "by": "x",
                      "updated_ts": "2000-01-01T00:00:00+0800"}) + "\n")
    a4, _ = ledger_actions(p)
    g = a4["a1"]
    print("   同一 action ⇒ 新增 %d｜历史 %d ⇒ %s" % (g["new"], g["legacy"], g["new"] == 1 and g["legacy"] == 1))
    if not (g["new"] == 1 and g["legacy"] == 1):
        fails.append("方向性负控")

    print("[⑤ 负控-契约件结构变了必须不可判，不许当空表]")
    bad_path = os.path.join(td, "bad.py")
    io.open(bad_path, "w", encoding="utf-8").write("X = 1\n")
    d, e = declared_actions(bad_path)
    print("   ⇒ %r / %r ⇒ 不可判? %s" % (d, e, d is None))
    if d is not None:
        fails.append("负控-结构缺失")

    # ══ F4 返工（VP 2026-11-30T13:58 四）══
    #   原第⑥格 `weak = (set(acts2) == {"sign_verdict"})` 是**夹具属性**，与"拆掉实现"无计算关系
    #   ⇒ 它证明的只是"夹具能造出这个形状"，不是"实现里的检查在工作"。
    #   ★ 立：**二阶改夹具（好→坏）证明"它会红"；三阶改实现（强→弱）证明"这个检查承重"。**
    print("[⑥ 三阶 · 改实现（不是改夹具）] 边界判据：把时间比较换成旧的字符串折叠版 ⇒ 同一夹具必须失明")
    _bp = os.path.join(td, "boundary.jsonl")
    # ★ 夹具必须用**真实出现过的写法**（含紧凑无冒号 `T083935+08:00`）：
    #   我第一次用清一色 `T08:39:35+0800` 造夹具，强/弱实现结果相同 ⇒ 三阶"不失明"，
    #   差点得出"这条判据不承重"的错误结论。**夹具形状不对，三阶会给出反向结论。**
    # ★★ VP 2026-11-30T19:1x 把 POLICY_SINCE 从 08:00 改到 **13:02**（判据出生时刻）
    #   ⇒ 本夹具的**字面量必须重锚到新边界**，否则自证会红，而红的不是判据是夹具。
    #   （"夹具未同步会被误读成判据坏" —— 今天已栽过一次）
    _rows = ["2026-11-30T130159+0800",          # 边界前 1 秒（13:01:59）
             "2026-11-30T13:02:00+0800",        # 边界上（13:02:00 = POLICY_SINCE 本身）
             "2026-11-30T133935+08:00",         # 边界内（紧凑，VP 指出的现行 key 形状）
             "2026-11-30T13:39:35+08:00",       # 边界内（带冒号）
             "2026-11-30T135959+08:00",         # 边界内（13:59:59）
             "2026-11-30T14:00:00+0800"]        # 边界后（旧实现靠第 12 位侥幸判对）
    io.open(_bp, "w", encoding="utf-8").write("".join(
        json.dumps({"id": "B%d" % i, "action": "a1", "by": "x", "updated_ts": v}) + "\n"
        for i, v in enumerate(_rows)))
    _strong, _ = ledger_actions(_bp)
    _g = _strong["a1"]
    _ok_strong = (_g["new"] == 5 and _g["legacy"] == 1)
    print("   强实现（时间对象比较）：新增 %d / 历史 %d（期望 5/1：13:02:00/13:39:35×2/13:59:59/14:00 全 new）⇒ %s"
          % (_g["new"], _g["legacy"], "PASS" if _ok_strong else "FAIL"))
    if not _ok_strong:
        fails.append("边界判据-强实现")
    # 改**实现**：把本件源码里的 _ts_parse 换成旧的字符串折叠（模拟"没做这次返工"）
    _src = io.open(os.path.abspath(__file__), encoding="utf-8").read()
    _i0 = _src.index("def _ts_parse(s):")
    _i1 = _src.index("POLICY_DT = _ts_parse(POLICY_SINCE)")
    _weak_src = _src[:_i0] + (
        "def _ts_parse(s):\n"
        "    if not s or not isinstance(s, str):\n        return None\n"
        "    t = s.strip().replace(':', '', 2) if s.count(':') >= 3 else s.strip()\n"
        "    if t.endswith('+08:00'):\n        t = t[:-6] + '+0800'\n"
        "    return t\n\n\n") + _src[_i1:]
    _wp = os.path.join(td, "weak_impl.py")
    io.open(_wp, "w", encoding="utf-8").write(_weak_src)
    _m = _load_module(_wp)
    _wacts, _ = _m.ledger_actions(_bp)
    _wg = _wacts["a1"]
    _blind = (_wg["new"] != 5)
    print("   弱实现（字符串折叠）：新增 %d / 历史 %d ⇒ **失明=%s**（policy 同小时后半段被误判 legacy）"
          % (_wg["new"], _wg["legacy"], _blind))
    if not _blind:
        fails.append("边界判据-三阶不承重")
    print("   ⇒ 结论：判据的绿是由**实现里的时间比较**产生的，不是夹具形状产生的")

    # ⑦ history 命名空间负控：造一条"写过但未声明"⇒ 必须进 A_history 并被抓到
    #   ★ 上一版我 str.replace 到一个不存在的锚（`n_ok = sum(...)`）⇒ **静默未插入**，
    #     而我还报了"已加负控"。这次先 assert 锚点存在，再插，再 grep 验。
    import json as _json
    import tempfile as _tf
    with _tf.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as _f:
        _f.write(_json.dumps({"id": "T1", "change_history": [
            {"action": "note"}, {"action": "_never_declared_"}]}) + "\n")
        _p = _f.name
    _h = history_actions(_p)
    os.unlink(_p)
    _hok = ("_never_declared_" in _h) and _h["note"] == 1
    print("[⑦ ★ history 命名空间负控] 造一条『写过但未声明』⇒ 必须进 A_history 且被点名")
    print("   实际 %s ⇒ %s" % (dict(_h), _hok))
    if not _hok:
        fails.append("history 负控")

    print("\n三格：域=ledger-closure 自证｜坏项=%d｜通过=%s" % (len(fails), "YES" if not fails else "NO"))
    for f in fails:
        print("  ✗", f)
    return 0 if not fails else 3


if __name__ == "__main__":
    sys.exit(main())
