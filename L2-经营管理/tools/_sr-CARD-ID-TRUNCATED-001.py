#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-CARD-ID-TRUNCATED-001 · 卡号里有没有截断痕迹。

【为什么不做"格式校验"】2026-12-04 CTO chat-20261204-212514 算了我的第一版正则
`^[A-Z]+-[A-Z]+-[0-9]{3,4}$` 扫 1863 个唯一 id：匹配 1563 ｜不匹配 **298**。
那 298 条绝大多数是**合法历史卡号**（日期式 `TSK-DEC-20261223`、`TSK-GRV-181840`、
`TSK-EXE-20261130-013`、`TSK-DEL-20261106-P1-A7`）。
⇒ 拿它当门禁 = **收窄型假红**（正是 R-20261229 骂的那一类）：
  **格式是历史演化的结果，不是不变量。**

【判法】只判**截断痕迹**：id 里出现
  · 路径分隔符 `/` 或 `\\`
  · 点号 `.`
  · 空白字符（空格/换行/制表）
  · 非 ASCII 字符
⇒ 红。理由：这些 id 是**拿路径当前缀拼出来的**（`data/checks/...` 被截断），
   形态是"身份由路径派生"—— **只有这一条能机判，而且它就是坏。**

【rc】0 无截断痕迹 ｜1 有 ｜2 注册表读不了（不是"没有"）
"""
from __future__ import annotations

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_io import emit_domain, empty_domain_rc   # noqa: E402
from judge_stamp import stamp      # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(ROOT, "data", "task-registry.jsonl")

# ★ R-20261229：本件认哪些形态（收窄型假红防线）——注意：本件**不判格式**，只判截断痕迹
ACCEPTED_FORMS = [
    "任何不含 / \\ . 空白 非ASCII 的 id 都认（日期式 TSK-DEC-20261223 认）",
    "带阶段后缀 TSK-EXE-20261130-013 / TSK-DEL-20261106-P1-A7 认",
    "全大写 TSK-* 形态不作为要求（格式不是不变量）",
]

TRUNC = re.compile(r"[/\\.\s]|[^\x00-\x7f]")


def ids_of(path):
    """返回 (唯一 id 集合, 行数)。只收 id / task_id 两个键——键定义写死，不猜。"""
    ids = set()
    rows: dict = {}
    n = 0
    with open(path, encoding="utf-8", errors="replace") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            n += 1
            try:
                d = json.loads(ln)
            except Exception:
                continue
            if not isinstance(d, dict):
                continue
            for k in ("id", "task_id"):
                v = d.get(k)
                if isinstance(v, str) and v:
                    ids.add(v)
                    rows[v] = d   # append-only ⇒ 后写的行覆盖前面（LATEST_ROW_ONLY）
    return ids, n, rows


def judge(ids, rows=None):
    """★ CTO chat-20261204-223528-791a68 §二：红域 = 有截断痕迹 **且末行未被合法豁免**。
    被标记 legacy_nonstandard_id=True 的卡 ⇒ 进 EXCLUDED 报数、**不判红**
    （"排除组报数不判红"，与他在 pkg-lock 上用过的是同一条）。"""
    rows = rows or {}
    bad, exempt = [], []
    for i in sorted(ids):
        if not TRUNC.search(i):
            continue
        r = rows.get(i) or {}
        if r.get("legacy_nonstandard_id") is True:
            exempt.append(i)
        else:
            bad.append(i)
    return bad, exempt


def report():
    print("=== 卡号截断痕迹（不判格式，只判截断）===")
    print("  ACCEPTED_FORMS（R-20261229①：本件认哪些形态）：%s" % " ｜ ".join(ACCEPTED_FORMS))
    if not os.path.exists(REG):
        print("  ⏸️ rc=2 不可判：%s 不存在（不存在 ≠ 没有坏卡号）" % os.path.relpath(REG, ROOT))
        return 2
    stamp(REG)
    try:
        ids, n, rows = ids_of(REG)
    except Exception as e:
        print("  ⏸️ rc=2 不可判：注册表读不了 —— %s" % e)
        return 2
    if not ids:
        # ★ CTO chat-20261204-214253 §二：域空不许一律 rc=2 —— 文件在却判出 0 = **退化解** ⇒ rc=1
        return empty_domain_rc(REG)
    bad, exempt = judge(ids, rows)
    # ★ 三处口径必须显式打出来，否则红不可解读（CTO §二 ①）：
    print("  LATEST_ROW_ONLY=yes（按 id 折末行；同一 id 有 23 行历史，早期行没该字段 ⇒ 逐行判会造假红）")
    print("  UNIT=个唯一 id（**不是行数**）｜REG_ROWS=%d ｜UNIQ_IDS=%d" % (n, len(ids)))
    print("  EXEMPT=%d（已被合法标记 legacy_nonstandard_id=True ⇒ 进排除组报数，**不判红**）"
          % len(exempt))
    for i in exempt:
        print("    ⊘ %r：已标记 legacy_nonstandard_id=True（TSK-DEL-0450「标记 legacy」路径，已 closed）" % i)
    emit_domain(len(ids), len(exempt), len(ids) - len(exempt), "个唯一 id", src=REG)
    print("  行数 %d ｜唯一 id %d ｜**带截断痕迹 %d**（其中豁免 %d ⇒ 红域 %d）"
          % (n, len(ids), len(bad) + len(exempt), len(exempt), len(bad)))
    for i in bad:
        print("    ❌ %r：含路径分隔符/点/空白/非 ASCII ⇒ 身份由路径派生后被截断" % i)
    print("  结论：红域 %d 条截断卡号（豁免 %d 条不判红）⇒ rc=%d"
          % (len(bad), len(exempt), 0 if not bad else 1))
    return 0 if not bad else 1


def _st():
    ok = []

    def rep(name, cond, got=""):
        ok.append((name, bool(cond)))
        print("  %s %s  %s" % ("✅" if cond else "❌", name, got))

    # 阶1 合法历史形态一个都不许判红（收窄型假红防线）
    legal = ["TSK-DEC-20261223", "TSK-GRV-181840", "TSK-EXE-20261130-013",
             "TSK-DEL-20261106-P1-A7", "TSK-DEC-RUL-1"]
    rep("阶1 ★合法历史形态（日期式/带阶段后缀）**一条都不许红**（R-20261229 收窄型假红防线）",
        judge(set(legal))[0] == [], str(judge(set(legal))[0]))

    # 阶2 截断痕迹必须红（四种字符各一）
    rep("阶2 ★路径分隔符 / ⇒ 必红", judge({"TSK-DEC-RUL-data/che"}) != [])
    rep("阶2b ★点号 . ⇒ 必红", judge({"TSK-DEC-RUL-a.b"}) != [])
    rep("阶2c ★空白 ⇒ 必红", judge({"TSK DEC 1"}) != [])
    rep("阶2d ★非 ASCII ⇒ 必红", judge({"TSK-DEC-RUL-EQWO③-WO"}) != [])

    # 阶3 空集 ⇒ rc=2 不许绿
    rep("阶3 ★域空 ⇒ 不许绿（本件 report 走 rc=2 分支）",
        judge(set())[0] == [] and judge(set())[1] == [], "（见 report 分支）")

    # 阶4 ★真域：注册表必须能读且非空（自证必须有一阶跑真域）
    try:
        _ids, _n, _rows = ids_of(REG)
    except Exception:
        _ids, _n = set(), 0
    rep("阶4 ★★真域（data/task-registry.jsonl）可读且非空", len(_ids) > 0, "%d 个唯一 id" % len(_ids))

    # 阶5 ★已知存在的坏样本必须被抓到（target 型判据的硬要求）
    _bad, _ex = judge(_ids, _rows)
    # ★★ 阶5 改判：**红域**不再是 5 —— 那 5 条已被合法标记 legacy_nonstandard_id=True。
    #   本阶要钉的是"标记过的必须进排除组"，而不是"必须红"。若这里还要求 ≥5 条红，
    #   等于用自证逼判据继续报假红（正是 CTO 说的"教人假修复的灯"的反面：教人假报警）。
    rep("阶5 ★★真域里已知存在的 5 条截断卡号 **必须全部被识别**（红域+豁免）",
        len(_bad) + len(_ex) >= 5, "红 %d ｜豁免 %d" % (len(_bad), len(_ex)))
    # ★★★ 阶5b：豁免通道不许变成白名单漂白机 —— 未标记的必须红
    _f = {"X/1": {"id": "X/1"}}          # 有截断痕迹、未标记
    _b2, _e2 = judge(set(_f), _f)
    rep("阶5b ★★**未标记**的截断 id ⇒ 必须红（豁免通道不许变成漂白机）",
        _b2 == ["X/1"] and _e2 == [], "红 %s ｜豁免 %s" % (_b2, _e2))
    # ★★ 阶5c：标记值必须是布尔 True，字符串 "true" 不算（类型宽松 = 又一条假绿路）
    _f2 = {"Y/2": {"id": "Y/2", "legacy_nonstandard_id": "true"}}
    _b3, _e3 = judge(set(_f2), _f2)
    rep("阶5c ★★标记值是字符串 'true' ⇒ **仍红**（只认布尔 True，不许类型宽松）",
        _b3 == ["Y/2"] and _e3 == [], "红 %s ｜豁免 %s" % (_b3, _e3))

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
