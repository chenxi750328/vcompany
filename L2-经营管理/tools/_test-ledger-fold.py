#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件：台账真值读法 = 同 id 顺序折叠（不再"末行胜"）。

陈方瑟 2026-11-28 12:23 实测：4 张卡的末行是**部分行**（backfill/纠正脚本只写改动键），
末行缺 agreements ⇒ 已双签的卡被读成「从未签」。她的原话：
「『同 id 末行胜』这个口径**假设末行是全量快照** —— 实测不成立。」

三阶判据：
  一阶 生产：真台账上「末行胜 vs 折叠」判定不同的卡数，必须等于她给的 4 张同名集合
  二阶 注入：造一张「先全量双签、后部分行」的卡 ⇒ 末行胜读成无签，折叠读成双签有效
  三阶 变异：把 fold 换成"末行胜"（= 退回旧口径）⇒ 二阶那组断言必须翻回"无签"

判据自带反例：三阶变异体必须 FAIL，否则说明二阶断言没牙（不是判据在起作用）。
"""
import copy
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import _ledger_io as L  # noqa: E402

OKS, FAILS = [], []


def check(name, cond, detail=""):
    (OKS if cond else FAILS).append(name)
    print(("  ✅ " if cond else "  ❌ ") + name + ("" if cond else "  ← " + str(detail)[:300]))


def bucket(ags):
    out = {}
    for a in ags or []:
        if isinstance(a, dict) and a.get("role"):
            out[a["role"]] = a.get("intent_hash")
    return out


def judge(row):
    b = bucket(row.get("agreements"))
    if not b:
        return "无签"
    if len(b) >= 2 and len(set(b.values())) == 1:
        return "双签有效"
    if len(b) >= 2:
        return "双签无效"
    return "单签"


def last_wins(rows):
    """变异体 / 旧口径：同 id 取末行。"""
    out = {}
    for r in rows:
        tid = r.get("id")
        if tid:
            out[tid] = r
    return out


def main():
    reg = os.path.join(ROOT, "data", "task-registry.jsonl")
    rows, bad = L.read_rows(reg, who="_test-ledger-fold")

    # ---------- 一阶：生产台账上两种读法的差异 ----------
    folded, info = L.fold_rows(rows)
    last = last_wins(rows)
    diffs = [tid for tid in folded
             if tid in last and judge(last[tid]) != judge(folded[tid])]
    expect = {"TSK-DEL-0343", "TSK-DEL-0345",
              "TSK-DSH-EXAM3-20261118-155456", "TSK-DSH-AUTH3-20261118-224719"}
    print("一阶 生产台账（域=task-registry.jsonl｜去重=同 id 折叠 vs 末行｜卡数 %d）" % len(folded))
    check("一阶 两种读法判定不同的卡 = 陈方瑟给的 4 张",
          set(diffs) == expect,
          "实际 %r｜多出 %r｜缺少 %r" % (sorted(diffs), sorted(set(diffs) - expect), sorted(expect - set(diffs))))
    check("一阶 4 张的方向都是 末行=无签 → 折叠=双签有效",
          all(judge(last[t]) == "无签" and judge(folded[t]) == "双签有效" for t in diffs if t in last),
          {t: (judge(last[t]), judge(folded[t])) for t in diffs if t in last})
    for t in sorted(expect & set(folded)):
        print("     %-30s 末行=%s → 折叠=%s（%d 行，%d 条部分行）"
              % (t, judge(last.get(t, {})), judge(folded[t]),
                 info[t]["rows"], info[t]["partial"]))

    # ---------- 二阶：注入一张「全量双签 + 后置部分行」的卡 ----------
    tid = "TSK-SYN-FOLD-0001"
    full = {"id": tid, "title": "合成：全量快照", "status": "in_progress",
            "acceptance_criteria": ["AC1"], "test_cases": ["C1"],
            "owner_seat": "chenxiaojiu",
            "agreements": [
                {"role": "dispatcher", "intent_hash": "h" * 8, "by": "DP"},
                {"role": "executor", "intent_hash": "h" * 8, "by": "chenfangxian"}],
            "change_history": [{"action": "intent_changed", "at": "2026-11-28T10:00:00+08:00"}]}
    partial = {"id": tid, "correction": "backfill-created_ts",
               "corrected_by": "script", "created_ts": "2026-11-21T16:38:42+08:00"}
    synth = copy.deepcopy(rows) + [full, partial]
    sf, sinfo = L.fold_rows(synth)
    sl = last_wins(synth)
    print("\n二阶 注入（合成卡 %s：全量双签行 + 后置部分行）" % tid)
    check("二阶 末行胜读成『无签』（复现陈方瑟的缺陷形态）",
          judge(sl[tid]) == "无签", judge(sl[tid]))
    check("二阶 折叠读成『双签有效』（修好了）",
          judge(sf[tid]) == "双签有效", judge(sf[tid]))
    check("二阶 部分行被识别（partial>=1 且 inherited 含 agreements）",
          sinfo[tid]["partial"] >= 1 and "agreements" in sinfo[tid]["inherited"],
          sinfo[tid])

    # ---------- 三阶：变异体（退回末行胜）必须让二阶翻红 ----------
    print("\n三阶 变异体：把真值读法换回『末行胜』")
    mutant = lambda rws: last_wins(rws)  # noqa: E731
    m = mutant(synth)
    check("三阶 变异体下二阶断言 FAIL（末行胜读成无签 ⇒ 说明二阶断言有牙）",
          judge(m[tid]) == "无签", judge(m[tid]))
    check("三阶 变异体下生产差异消失（4 张全变回无签 ⇒ 证明那 4 张正是被末行胜读没的）",
          set(t for t in expect if judge(mutant(rows).get(t, {})) == "无签") == expect,
          sorted(t for t in expect if judge(mutant(rows).get(t, {})) == "无签"))

    print("\n判定：✅%d ❌%d" % (len(OKS), len(FAILS)))
    print("合计", "三阶全过" if not FAILS else "有断言失败")
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
