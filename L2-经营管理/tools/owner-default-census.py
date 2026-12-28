#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""默认 owner 清点（TSK-DEC-0685｜896 的损害面量化，VP 925）。

背景数字（VP 实测 2026-11-28 16:36）：`owner_is_default=true` **214 张，owner 全是 chenxiaojiu**，
其中已终结 **173 张**（ruled 81 / executed 34 / rejected 33 / withdrawn 22 / closed 3），
最晚一张 16:25:07 —— **「谁执行」这个问题，214 张卡里没有一张被问过，默认值替所有人答了一遍。**

★ 本工具只判两件事，都必须是可复算的：
  --check    已终结（executed/closed/ruled/done/verified/accepted）且带 owner_is_default 的卡数
             == 0 ⇒ rc=0；否则 rc=2 并列出卡号（AC①②）
  --classify 214 张分三类：可归因 / 不可归因 / owner_unresolved，**分项之和必须机械等于总数**
             且每行含 `= N / 214`（902：分档不等于分账，读者不必自己加）

★ 「可归因」的口径写在代码里，不靠感觉：**只认事由文本里唯一命中一个编制内席位名**。
  命中 0 个或多个 ⇒ 不可归因（宁可判"反推不出"，也不要凑一个像真的名字 —— 那正是这张单要消灭的形态）。
  反推不出来 ⇒ 建议显式 `owner_unresolved`，而不是保留一个假的具体值（AC③④）。

★ 本件不能回答什么：不判某张卡的执行人到底是谁（那要人读事由）；只判"能不能从文本反推出唯一一人"。

用法：python3 tools/owner-default-census.py --check [--json] ｜ --classify [--json]
退出码：--check: 0 干净 / 2 有违规 ｜ --classify: 0 / 3 分账不平（自检失败）
"""
import json
import os
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.environ.get("TASK_REGISTRY") or os.path.join(BASE, "data", "task-registry.jsonl")
CLONES = os.environ.get("CLONES_JSON") or os.path.join(BASE, "config", "agnet", "clones.json")
TERMINAL = ("executed", "closed", "ruled", "done", "verified", "accepted")   # AC② 的判据口径
# VP 925 的"已终结 173"用了更宽的口径（含 rejected/withdrawn）：两者都要报，
# 否则读者会拿我的 118 和他的 173 比，得出一场不存在的分歧（陈方弦 16:29 单位那条）。
TERMINAL_BROAD = TERMINAL + ("rejected", "withdrawn")
TEXTED = ("subject", "note", "ref", "title", "origin_note", "reason")


def load():
    last = {}
    with open(REG, encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if isinstance(d, dict) and d.get("id"):
                last[d["id"]] = d
    return list(last.values())


def seat_names():
    """中文席位名 → ag_id，用于"事由里提到谁"的反推。

    ★ clones.json 里**没有** display_name 字段（我第一版按 display_name/name 取，结果一个都取不到 ⇒
      「可归因 0」不是数据说没人，是取名字的代码取错了字段）。人名在 `dsh_title`（如「陈小九-VP」）。
      名字若同时映射到多个 ag_id（同名不同分身）⇒ 丢弃，宁可判"反推不出"，也不要凑一个像真的名字。
    """
    import re
    cand = {}
    try:
        for c in json.load(open(CLONES, encoding="utf-8")).get("clones", []):
            ag = str(c.get("ledger_actor") or c.get("clone_id") or "")
            if not ag:
                continue
            blob = " ".join(str(c.get(k) or "") for k in ("dsh_title", "role", "note"))
            # ★ 只收两类：中文人名（陈X{2,}）与 ag_id 字面量。
            #   第一版连英文单词一起收，于是 clones.json 里 "tokens"/"compactions"/"assistant"
            #   也成了"席位名" ⇒ 任何含这些词的卡都被判"可归因"（判据自己制造假归因）。
            names_ = set(re.findall(r"陈[\u4e00-\u9fa5]{2}", blob))
            names_.add(str(c.get("clone_id") or ""))
            for nm in names_:
                if len(nm) >= 3:
                    cand.setdefault(nm, set()).add(ag)
    except Exception:
        pass
    return {nm: next(iter(ags)) for nm, ags in cand.items() if len(ags) == 1}


def offenders(cards):
    return [c for c in cards
            if c.get("owner_is_default") and str(c.get("status") or "") in TERMINAL]


def offenders_broad(cards):
    return [c for c in cards
            if c.get("owner_is_default") and str(c.get("status") or "") in TERMINAL_BROAD]


def classify(cards):
    names = seat_names()
    defaulted = [c for c in cards if c.get("owner_is_default")]
    total = len(defaulted)
    buckets = {"可归因": [], "不可归因": [], "owner_unresolved": []}
    for c in defaulted:
        if str(c.get("owner_seat") or "") == "owner_unresolved":
            buckets["owner_unresolved"].append(c["id"])
            continue
        blob = " ".join(str(c.get(k) or "") for k in TEXTED)
        hit = sorted({ag for nm, ag in names.items() if nm in blob})
        # 排除"默认值本人"：文本里提到 chenxiaojiu 不算归因（他就是那个假的值）
        hit = [h for h in hit if h != str(c.get("owner_seat") or "")]
        if len(hit) == 1:
            buckets["可归因"].append(c["id"])
        else:
            buckets["不可归因"].append(c["id"])
    return total, buckets


def main():
    ap = _UP()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--classify", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    cards = load()
    if a.check:
        bad = offenders(cards)
        wide = offenders_broad(cards)
        out = {"measured_at": _now(), "registry": REG, "total_cards": len(cards),
               "owner_is_default_cards": sum(1 for c in cards if c.get("owner_is_default")),
               "terminal_and_default": len(bad), "statuses": _hist(bad),
               "basis": "status in %s" % (TERMINAL,),
               "terminal_broad_and_default": len(wide), "statuses_broad": _hist(wide),
               "basis_broad": "status in %s（含 rejected/withdrawn，对齐 VP 925 的 173）" % (TERMINAL_BROAD,),
               "ids": [c["id"] for c in bad]}
        if a.json:
            print(json.dumps(out, ensure_ascii=False, indent=1))
        else:
            print("默认 owner 检查｜measured_at=%s｜台账 %d 张" % (out["measured_at"], out["total_cards"]))
            print("  owner_is_default=true：%d 张" % out["owner_is_default_cards"])
            print("  其中已终结（AC② 口径 status in %s）：%d 张 %s" % (out["basis"], len(bad), out["statuses"]))
            print("  其中已终结（宽口径，含 rejected/withdrawn，对齐 VP 925）：%d 张 %s"
                  % (len(wide), out["statuses_broad"]))
            if bad:
                print("  ⇒ rc=2。这些卡「谁执行」从未被回答，而状态已经走完：")
                for c in bad[:20]:
                    print("     · %-16s %-9s owner=%s" % (c["id"], c.get("status"), c.get("owner_seat")))
                if len(bad) > 20:
                    print("     … 其余 %d 张见 --json" % (len(bad) - 20))
        return 0 if not bad else 2
    if a.classify:
        total, b = classify(cards)
        out = {"measured_at": _now(), "total_defaulted": total,
               "buckets": {k: v for k, v in b.items()},
               "counts": {k: len(v) for k, v in b.items()}}
        ssum = sum(len(v) for v in b.values())
        if a.json:
            print(json.dumps(out, ensure_ascii=False, indent=1))
        else:
            print("默认 owner 分类｜measured_at=%s｜总数 %d" % (out["measured_at"], total))
            for k, v in b.items():
                print("  %-8s = %3d / %d" % (k, len(v), total))
            print("  分项之和 = %d / %d %s" % (ssum, total, "✅ 分账相等" if ssum == total else "❌ 分账不等"))
        return 0 if ssum == total else 3
    ap.error("需要 --check 或 --classify")
    return 5


def _hist(cards):
    h = {}
    for c in cards:
        s = str(c.get("status") or "?")
        h[s] = h.get(s, 0) + 1
    return h


def _now():
    import datetime as dt
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).replace(microsecond=0).isoformat()


if __name__ == "__main__":
    sys.exit(main())
