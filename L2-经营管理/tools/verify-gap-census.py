#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""终态卡为什么没有第二席核验：**三因分列**（不许压成一个数）。

背景：`verified_by_ag` 为空的卡一直被当成一个数报（428 / 427 / …），而它至少是几种完全不同的处境，
处置人各不相同（★ 下面这档是在陈正飞 04:59 的四格上再加一层判据后的结果，见 `signature_coverage`）：
  A 从没签过            ⇒ 建单侧（连执行/派单签都没有）
  B 签不覆盖当前内容    ⇒ **需重签**，不是去核验（拿旧签去核验 = 让第二席给过期内容背书）
  C 双签且对齐当前内容  ⇒ 这才是"只差第二席核验"（C 有 live pin / C- 只有 hash 对齐）
  D 其它（单签/部分）   ⇒ 人工看（只有 2 张，但**小格子最容易被并进大格子**，然后从此不再出现）
  E 判不了              ⇒ 无 hash / 算不出 live ⇒ 按 rc 阶梯报不可判，不并进 C

★ 为什么必须用 hash 而不是 `change_history` 里的 `intent_changed` 来判"签的是不是旧内容"：
  `intent_changed` 只说明**改过**，不说明**改完之后有没有重签**。实测 7 张卡两者都发生，
  其中 5 张最后一次签名在改动之后（= 已重签，属于 C- 而不是重签队列）。
  用事件判会把"已经重签好的卡"重新赶回重签队列 —— 返工，而且看不出来。

★ 口径（陈正飞 2026-11-29T04:50 与我共同确认；他先算出 428，我用同一口径复算）：
  值 @ 时刻｜分母域（哪个状态集合）｜去重读法（id 末行胜）—— 三者缺一，数字不可引用。
★ 判据（他 05:xx 的现场）：**"我读的这段文本里没有" ≠ "这份台账里没有"** ——
  报"不在/X 值"必须带：**范围（全卡/末行/某字段）+ 命令 + 时刻**。

用法：
  python3 tools/verify-gap-census.py                 # 人读
  python3 tools/verify-gap-census.py --json
退出码：0 正常｜3 独立谓词对不上（分档不可信）
"""
import argparse
import collections
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REGISTRY = os.path.join(ROOT, "data", "task-registry.jsonl")
TERMINAL = ("done", "closed")


def _live_hash(card, cache):
    """复用 `sign-supersede-audit.py` 的 live_hash（**不另写一套算法**：两个真源必然漂）。"""
    key = card.get("id")
    if key in cache:
        return cache[key]
    try:
        import importlib.util as _u
        sp = _u.spec_from_file_location("_ti", os.path.join(ROOT, "tools", "task-intent.py"))
        m = _u.module_from_spec(sp)
        sp.loader.exec_module(m)
        cache["_m"] = m
        h = m.intent_hash(card)["hash"]
    except Exception:
        h = None
    cache[key] = h
    return h


def load():
    rows = []
    for ln in io.open(REGISTRY, encoding="utf-8"):
        ln = ln.strip()
        if not ln:
            continue
        try:
            r = json.loads(ln)
        except json.JSONDecodeError:
            continue
        if r.get("id"):
            rows.append(r)
    return rows


def census(rows):
    last, hist = collections.OrderedDict(), collections.defaultdict(list)
    for r in rows:
        last[r["id"]] = r
        hist[r["id"]].append(r)
    term = {k: v for k, v in last.items() if str(v.get("status")) in TERMINAL}
    gap = [k for k, v in term.items() if not str(v.get("verified_by_ag") or "").strip()]
    cnt = collections.Counter()
    ex = collections.defaultdict(list)
    lh_cache = {}
    for k in gap:
        lsig = last[k].get("agreements") or []
        ever = any((h.get("agreements") or []) for h in hist[k]) or any((h.get("sign_history") or []) for h in hist[k])
        if not ever:
            cause = "A"
        elif not lsig:
            cause = "B"
        else:
            lh = _live_hash(last[k], lh_cache)
            roles = {str(a.get("role")) for a in lsig}
            judge = [a for a in lsig if str(a.get("role")) in ("dispatcher", "executor")]
            two = {"dispatcher", "executor"} <= roles
            if not lh or not judge or not all(a.get("intent_hash") for a in judge):
                cause = "E"
            elif any(a.get("signed_live_hash") for a in judge):
                ok = all(str(a.get("signed_live_hash")) == str(lh) for a in judge)
                cause = ("C" if (two and ok) else ("B" if two else "D"))
            elif two and all(str(a.get("intent_hash")) == str(lh) for a in judge):
                cause = "C-"                        # 对齐当前内容，但覆盖时刻判不了（无 live pin）
            elif two:
                cause = "B"                         # 双签，但 hash 已不对齐 ⇒ 需重签
            else:
                cause = "D"
        cnt[cause] += 1
        if len(ex[cause]) < 5:
            ex[cause].append(k)
    # ★ 第二遍独立数：不复用上面的分档循环，直接按字段数一遍
    keys = ("A", "B", "C", "C-", "D", "E")
    indep = {k2: 0 for k2 in keys}
    for k in gap:
        # 第二遍：不复用上面的分支树，从"能核验的前提"正面写一遍
        ags = last[k].get("agreements") or []
        signed_ever = bool(ags) or any((h.get("sign_history") or []) for h in hist[k])
        if not signed_ever:
            indep["A"] += 1
            continue
        if not ags:
            indep["B"] += 1
            continue
        lh = _live_hash(last[k], {})
        roles = set(str(a.get("role")) for a in ags)
        two = ("dispatcher" in roles) and ("executor" in roles)
        if not two:
            indep["D"] += 1
            continue
        if not lh:
            indep["E"] += 1
            continue
        pins = [a for a in ags if a.get("signed_live_hash")]
        if pins:
            indep["C" if all(str(a.get("signed_live_hash")) == str(lh) for a in ags
                             if a.get("role") in ("dispatcher", "executor")) else "B"] += 1
        elif all(str(a.get("intent_hash") or "") == str(lh) for a in ags
                 if a.get("role") in ("dispatcher", "executor")):
            indep["C-"] += 1
        else:
            indep["B"] += 1
    return {"rows": len(rows), "cards": len(last), "terminal_cards": len(term),
            "verified": len(term) - len(gap), "gap": len(gap),
            "by_cause": dict(cnt), "examples": {k: v for k, v in ex.items()},
            "independent": indep,
            # ★ 比较前三档必须**补齐零值**：`Counter` 只保留出现过的键（B 为 0 时没有这个键），
            #   直接比字典会把"某一档为 0"报成"分档不可信" —— 判据件的假阳性也是缺陷，
            #   而它比缺陷更坏：它会让真的不可信也一起被忽略。
            "identity_ok": (sum(cnt.values()) == len(gap) == sum(indep.values()))
                           and {k: cnt.get(k, 0) for k in keys} == indep,
            "status_split": dict(collections.Counter(str(last[k].get("status")) for k in gap))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    out = census(load())
    out["rule"] = "值 @ 时刻｜分母域=末行胜卡且 status∈{done,closed}｜去重=id 末行胜"
    out["ts"] = __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds")
    names = {"A": "从没签过（建单侧）",
             "B": "签不覆盖当前内容 ⇒ 需重签（不是去核验）",
             "C": "双签且覆盖当前内容（有 live pin）⇒ 只差第二席",
             "C-": "双签且 hash 对齐当前内容（无 live pin ⇒ 覆盖时刻判不了）",
             "D": "其它（单签/部分）⇒ 人工看",
             "E": "判不了（无 hash / 算不出 live）"}
    if a.json:
        print(json.dumps(out, ensure_ascii=False))
    else:
        print("台账 %d 行 → 末行胜 **%d** 卡｜终态(done/closed) **%d**｜已核验 %d｜**缺口 %d**"
              % (out["rows"], out["cards"], out["terminal_cards"], out["verified"], out["gap"]))
        print("  口径：%s｜时刻 %s" % (out["rule"], out["ts"]))
        for k in ("A", "B", "C", "C-", "D", "E"):
            if not out["by_cause"].get(k):
                continue
            print("  %-2s %-34s %4d  例:%s" % (k, names[k], out["by_cause"].get(k, 0),
                                               ",".join((out["examples"].get(k) or [])[:4])))
        _sum = sum(out["by_cause"].values())
        print("  可加性：%s = **%d** = 缺口 %d ⇒ %s"
              % ("+".join("%d" % out["by_cause"].get(k, 0) for k in ("A", "B", "C", "C-", "D", "E")),
                 _sum, out["gap"], "✅" if _sum == out["gap"] else "❌"))
        print("  终态分布：%s" % json.dumps(out["status_split"], ensure_ascii=False))
        print("  独立谓词（第二遍数法）：%s ⇒ %s"
              % (out["independent"], "一致" if out["identity_ok"] else "**不一致（分档不可信）**"))
    return 0 if out["identity_ok"] else 3


if __name__ == "__main__":
    sys.exit(main())
