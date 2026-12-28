#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""状态词表一致性对账（只读）—— 陈方瑟 2026-11-28 15:05 提的那条红的结构根因。

她的实测（我独立复现）：真台账 DEC 类别里有 `withdrawn` 25 张 + `superseded` 1 张，
而 `config/task-status-classes.json` 里两个词都没有 ⇒ `field-source-gate` 读侧抛 UnknownState，
`_test-field-source-20261126.py` 51/53 红。

★ 但根因**不是"词表少了两个词"**，是 **状态词表有两处真源**：
  ① 写入侧 `tools/task-update.py:VALID_STATUSES`（决定"能不能写进去"）
  ② 读侧 `config/task-status-classes.json`（决定"这个状态算活跃还是等待"）
  实测：DEC 的 VALID_STATUSES **含 withdrawn**（0577 F19 加的），classes.json **没有** ⇒
       写入侧放行的状态，读侧不认识。**任何一边单独改都会再裂一次。**
  `superseded` 更狠：两边都没有，它是 GOV-16 顶替通道留下的（TSK-DEC-0465）。

所以本件回答的问题只有一个：**写入侧允许的 ∪ 台账里实际存在的，是否 ⊆ 词表？**
输出三档（并档就会有人拿总数去质疑闸门）：
  A 写入侧允许、词表没有   ← 下一次写入就会造出读侧炸的卡
  B 台账已存在、两边都没有 ← 已经在炸的
  C 词表有、写入侧不允许   ← 只影响"能不能用"，不炸

★ 2026-11-28 15:56 陈方瑟两条修正，已落进本件：

一、**A 不是一档**：A 里"台账 0 张"的那些是**未来违约**（下一次写入才会造出来，处置=改写入侧），
    与"台账已有 25 张"的 **已经在炸**（处置=补词表）不是一个数。
    ⇒ 输出分 `found`（已发生，能点名到卡）｜`potential`（潜在，台账 0 张），
      并给 `partition_ok`：A+B 必须 = found + potential。**并档就会让两种处置共用一个数。**

二、**检查器不是根治，同源才是**（她的原话）：
    「能用同源消灭的错误，不该长期住在检查器里 —— 检查器是给"消灭不了"的那一类用的。」
    ⇒ 根治形态（GOV-CHANGE，本件不代批）：让写入侧的合法集**从 classes.json 读**
      （或两者同读一份 `config/status-registry.json`），于是 A/B/C **结构上不可能出现**；
      本件降级为**回归守卫**（防有人又把常量写回去），而不是"日常对账"。
      ★ 风险她说得具体：今晚已有 4 件判据常红，**红一旦日常化，下一个人就会开始说"这红一直有，不重要"。**

失效方向声明（她 2026-11-28 15:56 查过并确认）：
  · `reconcile()` 里 `m.VALID_STATUSES` 是**直接取属性**（无 getattr 兜底）⇒ 属性没了会 AttributeError 崩，
    **不会静默读成空集而假绿**；
  · `vocab_from_classes` 用 `cfg.get("classes") or {}` ⇒ 结构变了会读成空词表 ⇒ A 变全量 ⇒ 红。
  ⇒ 两处都 **fail-closed**。本声明写在件头，是因为"失效方向"决定这个红能不能被信任。
"""
import argparse
import importlib.util
import json
import os
import sys

ROOT = "/home/cx/dptest"
CLASSES = os.path.join(ROOT, "config", "task-status-classes.json")


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def vocab_from_classes(path=CLASSES):
    cfg = json.load(open(path, encoding="utf-8"))
    out = {}
    for cls, body in (cfg.get("classes") or {}).items():
        for st in (body.get("statuses") or []):
            out.setdefault(str(st), cls)
    return out


def ledger_statuses(registry=os.path.join(ROOT, "data", "task-registry.jsonl")):
    """按 id 折叠取末行（历史行不改，末行是现值）。"""
    last = {}
    with open(registry, encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            last[str(d.get("id"))] = d
    by_cat = {}
    for tid, d in last.items():
        cat = str(d.get("category") or "?")
        st = str(d.get("status") or "?")
        by_cat.setdefault(cat, {}).setdefault(st, []).append(tid)
    return by_cat


def reconcile(classes_path=CLASSES, registry=os.path.join(ROOT, "data", "task-registry.jsonl")):
    m = _load(os.path.join(ROOT, "tools", "task-update.py"), "tu_for_statusvocab")
    valid = {k: set(v) for k, v in m.VALID_STATUSES.items()}
    vocab = vocab_from_classes(classes_path)
    by_cat = ledger_statuses(registry)
    A, B, C = [], [], []
    for cat, sts in valid.items():
        for st in sorted(sts):
            if st not in vocab:
                A.append({"category": cat, "status": st,
                          "in_ledger": len(by_cat.get(cat, {}).get(st) or [])})
    for cat, sts in by_cat.items():
        for st, ids in sts.items():
            if st not in vocab and st not in valid.get(cat, set()):
                B.append({"category": cat, "status": st, "in_ledger": len(ids), "ids": ids[:5]})
    for cat, sts in valid.items():
        for st in sorted(vocab):
            if st not in sts:
                C.append({"category": cat, "status": st})
    # ★★ 陈方瑟 2026-11-28 15:56：**「已经在炸」与「下一次就会炸」不是一个数。**
    #   她指出我把 A=4 捆在一起，而其中 3 个"台账 0 张"是**未来违约**，与 25 张已在台账里的
    #   DEC/withdrawn 处置完全不同（前者改写入侧，后者补词表）。
    #   她自己那条口径（rc=5 那支）正是同族：**没有分母的"部分"，读者只能读成"大体没问题"。**
    found = [x for x in A if x["in_ledger"] > 0] + B           # 已经在炸：能点名到卡
    potential = [x for x in A if x["in_ledger"] == 0]          # 未来违约：台账 0 张
    return {"classes": classes_path, "registry": registry,
            "classes_vocab_size": len(vocab),
            "A_write_allows_not_in_vocab": A,
            "B_ledger_has_neither": B,
            "C_vocab_only": C,
            # 两档必须分开报：found 能点名到卡 ⇒ 修数据/补词表；potential 台账 0 张 ⇒ 改写入侧
            "found_count": len(found),
            "found_cards": sum(x["in_ledger"] for x in found),
            "potential_count": len(potential),
            "potential_cards": 0,
            "partition_ok": len(found) + len(potential) == len(A) + len(B),
            # ★ 陈方瑟 2026-11-28 19:07 §四：**「不可信」必须是一个字段，不是一种语气。**
            #   词表没闭合时，任何按 state 分布的"结论级"引用都不成立 —— 这个判断由件自己报出来，
            #   不靠读信的人记得"当时还没补词表"。
            "vocab_complete": not A and not B,
            "vocab_gap": sorted({"%s/%s" % (x["category"], x["status"]) for x in A + B}),
            "ok": not A and not B}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--classes", default=CLASSES)
    ap.add_argument("--registry", default=os.path.join(ROOT, "data", "task-registry.jsonl"))
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    r = reconcile(a.classes, a.registry)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0 if r["ok"] else 1
    print("状态词表一致性（只读）｜写入侧 tools/task-update.py:VALID_STATUSES vs 词表 %s" % a.classes)
    print("词表状态数 %d" % r["classes_vocab_size"])
    print()
    print("  A 写入侧允许、词表没有：%d" % len(r["A_write_allows_not_in_vocab"]))
    for x in r["A_write_allows_not_in_vocab"]:
        tag = "**已经在炸**（台账已有 %d 张 ⇒ 补词表）" % x["in_ledger"] if x["in_ledger"] > 0 \
              else "**未来违约**（台账 0 张 ⇒ 下一次写入才会造出来，处置是改写入侧）"
        print("    %-4s %-22s %s" % (x["category"], x["status"], tag))
    print("  B 台账已存在、两边都没有：%d" % len(r["B_ledger_has_neither"]))
    for x in r["B_ledger_has_neither"]:
        print("    %-4s %-22s 台账 %d 张（%s）⇒ **已经在炸**"
              % (x["category"], x["status"], x["in_ledger"], ",".join(x["ids"][:3])))
    print("  C 词表有、写入侧不允许：%d（只影响能否使用，不炸读侧）" % len(r["C_vocab_only"]))
    print()
    print("  ★ 两档分开记（陈方瑟 2026-11-28 15:56）："
          "**已发生 found=%d 项 / %d 张卡**｜**潜在 potential=%d 项 / %d 张卡**"
          % (r["found_count"], r["found_cards"], r["potential_count"], r["potential_cards"]))
    print("    处置不同：found ⇒ 修数据/补词表（今天就能点名到卡）；potential ⇒ 改写入侧（禁写或补词表）")
    print("    分项加得齐：A+B = %d 项 = found %d + potential %d ⇒ %s"
          % (len(r["A_write_allows_not_in_vocab"]) + len(r["B_ledger_has_neither"]),
             r["found_count"], r["potential_count"], "✅" if r["partition_ok"] else "❌ 分项对不上"))
    print()
    print("  vocab_complete=%s｜vocab_gap=%s"
          % (r["vocab_complete"], r["vocab_gap"] or "[]"))
    if not r["vocab_complete"]:
        print("  ★ 本报表的 state 分布**不得进入结论级引用**（只许当观测）：词表未闭合 ⇒ 缺 %d 个词"
              % len(r["vocab_gap"]))
    print("  ⇒ %s" % ("一致（写入侧 ⊆ 词表）" if r["ok"] else "**不一致**：一边单独改会再裂一次，须同一份改动同时落两处（GOV-CHANGE）"))
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
