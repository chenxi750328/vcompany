#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""回归用例 SR-LEDGER-BLOCKED-001-02（FT-LEDGER-BLOCKED-001）
量法三件（缺一不算）：字段=`revert_reason`｜位置=`startswith(('NODISPATCH:','WAITSEAT:','WAITEXTERNAL:'))` 大写化后｜域=按 id 取末行去重。

★ 为什么必须带基线（本单实测逼出来的，与 claims.jsonl 同一个坑）：
  现读 task-registry.jsonl 13065 行，blocked 686 张：
    带合法前缀 427（行号 4021..12998）｜不带 259（行号 5..9504）
  不带前缀的 259 张是**存量**（241 张 revert_reason 是中文行政备注「撤销误标 stale：…」+18 张空），
  按「全部必须带前缀」判 ⇒ **恒红，且红在历史数据身上，改不了也不该改**（改历史违反 append-only）。
  ⇒ 正确形态 = **基线制**：
       基线 = 不带前缀的 blocked 最大行号（现读 9504）
       基线之后的 blocked 行必须带前缀（现读 10 张，全合规）
       基线之前的不合规存量 **计数报出来、记「豁免·未检」**，不判红、也不冒充绿
  ★ 基线用**行号**不用时间戳：这些卡的时间字段大量为空（实测按 ts 取范围得到空串），
    时间戳基线会被"带旧 ts 回填"逃掉 —— 与 claims.jsonl 那次是同一个理由。

三态：绿 / 红 / 未检（基线之后没有新增 blocked 行时，主判据"未检"，不冒充绿）
rc：0 绿 ｜ 1 红 ｜ 2 不可判

用法：
  python3 tools/_sr-LEDGER-BLOCKED-001-02.py            # 判生产台账
  python3 tools/_sr-LEDGER-BLOCKED-001-02.py --file X   # 判指定文件（夹具/沙箱用）
  python3 tools/_sr-LEDGER-BLOCKED-001-02.py --selftest # 自证：造坏数据必须能红
"""
from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(ROOT, "data/task-registry.jsonl")
PREFIXES = ("NODISPATCH:", "WAITSEAT:", "WAITEXTERNAL:")
FIELD = "revert_reason"

# 存量基线（固定常量，2026-12-04 首测时 task-registry.jsonl 的物理行号）。
# 语义：**这一行及之前**的 blocked 不合规算历史存量，豁免并计数；**这一行之后**必须合规。
# 改这个数 = 承认"把一段历史划进豁免"，必须写清理由，且只能往小改（往大改会放过新违规）。
BASELINE_LINE = 9504


def load(path):
    rows = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if isinstance(d, dict):
                rows.append(d)
    return rows


def per_id_last_line(rows, idkey=("task_id", "id")):
    """域 = 按 id 取末行去重 → {id: (行号, 卡)}；行号 1-based 对应文件物理行（跳过坏行会影响，故另记）"""
    out = {}
    for i, d in enumerate(rows, 1):
        k = None
        for kk in idkey:
            if d.get(kk):
                k = str(d.get(kk))
                break
        if k is None:
            continue
        out[k] = (i, d)          # 后面的覆盖前面 = 取末行
    return out


def conforms(card):
    v = card.get(FIELD)
    if not isinstance(v, str):
        return False
    return v.upper().startswith(PREFIXES)


def judge(rows, baseline=None):
    last = per_id_last_line(rows)
    blocked = [(i, d) for i, d in last.values() if d.get("status") == "blocked"]
    bad = [(i, d) for i, d in blocked if not conforms(d)]
    ok = [(i, d) for i, d in blocked if conforms(d)]

    # ★★ 基线必须是**固定常量**，绝不能由被测数据自己算出来。
    #   我第一版写成 baseline = max(不合规行号) —— 一测就露馅：
    #   新增一张不合规卡 ⇒ 它自己把基线推到自己身后 ⇒ 永远落在"基线之后"之外 ⇒ **判据永绿**。
    #   这不是实现细节，是判据的定义问题：**基线若随数据漂移，判据就没有域**。
    baseline = BASELINE_LINE if baseline is None else baseline

    # 主判据只看基线之后
    inc_bad = [(i, d) for i, d in bad if i > baseline]
    inc_ok = [(i, d) for i, d in ok if i > baseline]
    inc_all = [(i, d) for i, d in blocked if i > baseline]

    res = {
        "blocked_total": len(blocked),
        "conform": len(ok),
        "nonconform": len(bad),
        "baseline_line": baseline,
        "inc_total": len(inc_all),
        "inc_conform": len(inc_ok),
        "inc_bad": [(i, str(d.get("task_id") or d.get("id")), str(d.get(FIELD))[:40])
                    for i, d in inc_bad[:8]],
    }
    if not inc_all:
        res["state"] = "未检"
        res["why"] = "基线之后没有新增 blocked 行 ⇒ 主判据在空集上，不冒充绿"
    elif inc_bad:
        res["state"] = "红"
        res["why"] = "基线之后 %d 张 blocked 缺 %s 前缀" % (len(inc_bad), FIELD)
    else:
        res["state"] = "绿"
        res["why"] = "基线之后 %d 张 blocked 全带前缀（存量 %d 张豁免，见下）" % (len(inc_all), len(bad))
    # 存量单列，不混进主判据
    res["legacy_exempt"] = [
        {"line": i, "id": str(d.get("task_id") or d.get("id")),
         "reason": str(d.get(FIELD) or "")[:36]} for i, d in bad[:5]
    ]
    return res


def report(r):
    print("=== SR-LEDGER-BLOCKED-001-02 · 量法三件 ===")
    print("  字段 %s ｜ 位置 startswith(%s) 大写化后 ｜ 域 按 id 取末行去重"
          % (FIELD, ",".join(PREFIXES)))
    print()
    print("  blocked 卡（去重后） %d 张：合规 %d ｜ 不合规 %d"
          % (r["blocked_total"], r["conform"], r["nonconform"]))
    print("  基线行号 %d（固定常量：该行及之前的 blocked 不合规算历史存量，豁免并计数）" % r["baseline_line"])
    print("  基线之后 blocked %d 张：合规 %d ｜ 不合规 %d"
          % (r["inc_total"], r["inc_conform"], len(r["inc_bad"])))
    print()
    for x in r["inc_bad"]:
        print("     ✗ 行%d %s  %s" % (x[0], x[1][:30], x[2]))
    print()
    if r["nonconform"]:
        print("  ⏭️  存量豁免 %d 张（基线之前，按 append-only 不改历史，记「未检」不判红）："
              % r["nonconform"])
        for x in r["legacy_exempt"]:
            print("       行%-6d %-30s %s" % (x["line"], x["id"][:30], x["reason"]))
    print()
    print("  结果：%s —— %s" % (r["state"], r["why"]))
    return 0 if r["state"] == "绿" else (1 if r["state"] == "红" else 2)


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    P = {"status": "blocked", "revert_reason": "NODISPATCH: 无人可派"}

    # 阶1 基线之后全合规 ⇒ 绿
    r = judge([{"id": "A", "status": "blocked", "revert_reason": "撤销旧备注"},
               {"id": "B", **P}], baseline=1)
    rep("阶1 存量不合规+新增合规 ⇒ 绿", r["state"] == "绿", r["why"])

    # 阶2 ★ 基线之后新增一张不合规 ⇒ 必须红（这就是"用例能红"）
    r = judge([{"id": "A", "status": "blocked", "revert_reason": "撤销旧备注"},
               {"id": "B", **P},
               {"id": "C", "status": "blocked", "revert_reason": "随手写的理由"}], baseline=1)
    rep("阶2 基线之后新增一张不带前缀 ⇒ 红", r["state"] == "红", r["why"])

    # 阶3 小写前缀必须算合规（原文要求「大写化后」判）
    r = judge([{"id": "A", "status": "blocked", "revert_reason": "旧备注"},
               {"id": "B", "status": "blocked", "revert_reason": "waitseat: 等席位"}], baseline=1)
    rep("阶3 小写前缀算合规（大写化后再判）", r["state"] == "绿", r["why"])

    # 阶4 空 revert_reason 必须算不合规
    r = judge([{"id": "A", "status": "blocked", "revert_reason": "旧备注"},
               {"id": "B", "status": "blocked"}], baseline=1)
    rep("阶4 空 revert_reason ⇒ 红", r["state"] == "红", r["why"])

    # 阶5 ★ 基线之后零新增 blocked ⇒ 未检，不许冒充绿（只有第 1 行存量，基线=1）
    r = judge([{"id": "A", "status": "blocked", "revert_reason": "旧备注"}], baseline=1)
    rep("阶5 基线之后零新增 ⇒ 未检（不冒充绿）", r["state"] == "未检", r["why"])

    # 阶6 域=取末行：同一 id 前一行不合规、后一行合规 ⇒ 以末行为准 ⇒ 绿
    r = judge([{"id": "A", "status": "blocked", "revert_reason": "旧备注"},
               {"id": "B", **P},
               {"id": "A", "status": "blocked", "revert_reason": "NODISPATCH: 补的"}], baseline=1)
    rep("阶6 域取末行：同 id 后行合规即算合规", r["state"] == "绿", r["why"])

    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=REG)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return _st()
    if not os.path.isfile(a.file):
        print("⏭️  不可判：%s 不存在" % a.file)
        return 2
    return report(judge(load(a.file)))


if __name__ == "__main__":
    sys.exit(main())
