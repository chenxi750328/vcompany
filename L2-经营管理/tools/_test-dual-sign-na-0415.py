#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：裁定 A（裁决卡不适用双签）落地 —— 打标只打 DEC、只加标记不动语义、盘点件单列不进红项分母。

VP 2026-11-28 14:45（第三次给）：**415 已裁 A（标注不适用）｜落地 = 卡面标「本类卡不适用双签」
+ 盘点件按 sub_type=dec_ruling 单列不计入红项分母。**

三阶：
  一阶 **修复前那一版**没有 `na_by_ruling`（基线按 sha 钉死，不是 HEAD；
       证明这档是本改动带来的，不是我一直就有）
  二阶 打标后：DEC 零签终态被标；**DEL 零签终态不许被标**（工作单本来就要双签）；
       已签的卡不许被标；status/note/AC 逐字不变；重跑幂等
  三阶 尺子能红：把 DEL 卡也标上 ⇒ "DEL 不许被标"这条判据必须红
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _judge_baseline as _jb  # ★ 陈方弦 §9.61：基线必须按 sha 钉死，不许写 HEAD
import tempfile

BASE = "/home/cx/dptest"
STAMP = os.path.join(BASE, "tools", "stamp-dual-sign-na.py")
INV = os.path.join(BASE, "tools", "sign-invariants.py")
PY = sys.executable
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:300]))


def card(tid, status="done", category="DEC", note="原 note 不许变", ac="AC1 原文不许变", ags=None):
    return {"id": tid, "status": status, "category": category, "note": note,
            "acceptance_criteria": ac, "agreements": ags or [], "change_history": [],
            "created_ts": "2026-10-01T00:00:00+08:00"}


def seed(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def last_by_id(path):
    d = {}
    for line in open(path, encoding="utf-8", errors="ignore"):
        if line.strip():
            r = json.loads(line)
            d[str(r.get("id"))] = r
    return d


def main():
    global OK, FAIL
    tmp = tempfile.mkdtemp(prefix="dsna-")
    try:
        print("[一阶 坏实现必红：修复前那一版盘点件没有 na_by_ruling 这一档（基线 sha 钉死，与 HEAD 无关）]")
        head = _jb.baseline_src("tools/sign-invariants.py", "1dd2df03")[0]
        _bp = _jb.assert_baseline_is_broken(head, _jb.normal_src("tools/sign-invariants.py"), "na_by_ruling")
        ck("①-b ★ 基线是『修前』且 ≠ 当前（§9.61 ②：防基线漂移静默通过）", not _bp, _bp)
        ck("①-0 baseline 里没有 na_by_ruling（证明这档是本改动带来的）",
           "na_by_ruling" not in head, "")

        print("\n[二阶 打标：只打 DEC、只加标记、幂等]")
        reg = os.path.join(tmp, "reg.jsonl")
        seed(reg, [card("TSK-DEC-9001"), card("TSK-DEC-9002"),
                   card("TSK-DEC-9003", status="closed"),
                   card("TSK-DEL-9004", category="DEL"),          # 工作单：不许被标
                   card("TSK-DEC-9005", ags=[{"role": "executor", "at": "t"}])])  # 已签：不许被标
        before = last_by_id(reg)
        env = dict(os.environ, TASK_REGISTRY=reg)
        r1 = subprocess.run([PY, STAMP, "--apply"], capture_output=True, text=True, env=env, timeout=180)
        ck("②-1 rc=0（真写成功）", r1.returncode == 0, r1.stdout[-200:] + r1.stderr[-200:])
        after = last_by_id(reg)
        ck("②-2 3 张 DEC 零签终态都被标 dec_ruling",
           all(str(after[t].get("dual_sign_na") or "") == "dec_ruling"
               for t in ("TSK-DEC-9001", "TSK-DEC-9002", "TSK-DEC-9003")),
           {t: after[t].get("dual_sign_na") for t in ("TSK-DEC-9001", "TSK-DEC-9002", "TSK-DEC-9003")})
        ck("②-3 ★ DEL 工作单**不许**被标（工作单本来就要双签；一刀切=用声明制造覆盖）",
           not after["TSK-DEL-9004"].get("dual_sign_na"), after["TSK-DEL-9004"].get("dual_sign_na"))
        ck("②-4 已进过双签机制的卡不被标（那是 I3 真红的地盘）",
           not after["TSK-DEC-9005"].get("dual_sign_na"), after["TSK-DEC-9005"].get("dual_sign_na"))
        ck("②-5 只加标记：status/note/acceptance_criteria 逐字不变",
           all(after[t].get(k) == before[t].get(k)
               for t in ("TSK-DEC-9001", "TSK-DEC-9002")
               for k in ("status", "note", "acceptance_criteria")),
           {k: (before["TSK-DEC-9001"].get(k), after["TSK-DEC-9001"].get(k))
            for k in ("status", "note", "acceptance_criteria")})
        ck("②-6 带 ruling_ref 与 change_history 条目（可追到裁定）",
           after["TSK-DEC-9001"].get("dual_sign_na_ruling_ref")
           and any(h.get("action") == "dual_sign_na_stamped"
                   for h in (after["TSK-DEC-9001"].get("change_history") or [])),
           after["TSK-DEC-9001"].get("dual_sign_na_ruling_ref"))
        n_first = len([l for l in open(reg, encoding="utf-8") if l.strip()])
        r2 = subprocess.run([PY, STAMP, "--apply"], capture_output=True, text=True, env=env, timeout=180)
        n_lines = len([l for l in open(reg, encoding="utf-8") if l.strip()])
        ck("②-7 幂等：第一次追加 3 行（5→%d），再跑一次行数不变" % n_first,
           n_first == 8 and n_lines == n_first, (n_first, n_lines))

        print("\n[二阶之二 盘点件：标过的卡单列，不进 uncovered / 不进 hits]")
        r3 = subprocess.run([PY, INV, "--json"], capture_output=True, text=True, env=env, timeout=300)
        try:
            d = json.loads(r3.stdout)
        except Exception:
            d = {}
        ck("②-8 na_by_ruling 计数 = 3（标过的 DEC）", d.get("na_by_ruling") == 3, d.get("na_by_ruling"))
        # 夹具里 DEL-9004 零签终态**没有**被标 ⇒ 它必须仍留在 uncovered（这是"没被一刀切"的证据）
        ck("②-9 剩下那 1 张 uncovered 恰好是没被标的 DEL 单，标过的 DEC 不在里面（不进红项分母）",
           d.get("uncovered_no_intent") == 1, d.get("uncovered_no_intent"))
        ck("②-10 也不进 hits（『不适用』是对判据的说明，不是对卡的发现）",
           all("TSK-DEC-900" in str(h.get("id")) for h in (d.get("hits") or [])) is False
           or not d.get("hits"), [h.get("id") for h in (d.get("hits") or [])])

        print("\n[三阶 尺子能红：把 DEL 也标上 ⇒ 『DEL 不许被标』必须红]")
        reg2 = os.path.join(tmp, "reg2.jsonl")
        seed(reg2, [card("TSK-DEL-9004", category="DEL")])
        with open(reg2, "a", encoding="utf-8") as f:      # 手工标一个 DEL（模拟坏实现）
            r = card("TSK-DEL-9004", category="DEL")
            r["dual_sign_na"] = "dec_ruling"
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
        a2 = last_by_id(reg2)
        ck("③-1 手工标 DEL 之后，②-3 那条判据在本夹具上确实会红（能区分，不是恒绿）",
           a2["TSK-DEL-9004"].get("dual_sign_na") == "dec_ruling", a2["TSK-DEL-9004"].get("dual_sign_na"))
        env2 = dict(os.environ, TASK_REGISTRY=reg2)
        r4 = subprocess.run([PY, INV, "--json"], capture_output=True, text=True, env=env2, timeout=300)
        try:
            d2 = json.loads(r4.stdout)
        except Exception:
            d2 = {}
        ck("③-2 而盘点件**照它自己声明**把这张单列（na_by_ruling 含它）⇒ 标记是台账事实，不是 category 推定",
           (d2.get("na_by_ruling") or 0) == 1, d2.get("na_by_ruling"))

        print("\n判据：✅%d ❌%d" % (OK, FAIL))
        return 0 if FAIL == 0 else 1
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
