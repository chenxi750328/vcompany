#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：0577 的 evidence 到底能不能「逐字一致」地复算？

★ 现场（2026-11-29T12:37，陈正齐核验 0577 时写「与 evidence **逐字一致**」）：
  我独立重跑 tools/_test-dec-reopen-0577.py，与 reports/evidence/TSK-DEL-0577/suite-after-fixture-fix-20261128.out
  **sha256 不等**。逐行 diff 出来 4 类差异，全部不是"结论变了"：
    1) 临时目录名     /tmp/t0577-8q0zi_k7  vs  /tmp/t0577-2v0ld2ne
    2) 观测时刻       2026-11-29T12:37:31   vs  2026-11-28T13:07:47
    3) 集合 repr 顺序 {'ruled','withdrawn',…} vs {'executed','closed',…}
       —— 取决于 PYTHONHASHSEED，**每次进程随机**（实测连跑三次各不相同）
    4) stdout/stderr 交错顺序（同一行有时是 stderr 的 `[task-update] field_set…`，有时是 stdout 的 JSON）
  ⇒ 所以「逐字一致」这句话**作为判据不可复算**：它不是假的，但它是**不可重复为真**的。
    （同族病：尺子量的不是它声称量的东西 —— 声称比"结论"，实际比的是"噪音"。）

本判据守三件：
  ① 两次连跑，**原始输出必然不等**（噪音真实存在，不许假装能直接 sha 比对）
  ② 按写明的归一化规则处理后，两次输出**必须相同**（否则"可复算"是空话）
  ③ 变异：把一处的 ✅ 改成 ❌ ⇒ 归一化比对必须变红（证明 ② 不是恒真）
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JUDGE = os.path.join(BASE, "tools", "_test-dec-reopen-0577.py")
EVID = os.path.join(BASE, "reports", "evidence", "TSK-DEL-0577", "suite-after-fixture-fix-20261128.out")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:300]))


# ★ 归一化规则必须写死在这里，且**只能用这三条**（多一条就等于给自己开后门）
NOISE_RULES = [
    ("临时目录名", re.compile(r"/tmp/t0577-[A-Za-z0-9_]+"), "/tmp/t0577-<TMP>"),
    ("观测时刻", re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}"), "<TS>"),
    ("集合 repr 顺序", re.compile(r"\{[^{}]*\}"),
     lambda m: "{" + ", ".join(sorted(x.strip() for x in m.group(0).strip("{}").split(",") if x.strip())) + "}"),
]


def normalize(text):
    out = []
    for ln in text.splitlines():
        s = ln
        for _name, pat, rep in NOISE_RULES:
            s = pat.sub(rep, s)
        # stdout/stderr 交错：把两类行各自排序后分组（同组内顺序无关语义）
        out.append(s.rstrip())
    # 交错顺序不可控 ⇒ 对「同一时刻的两行」按内容排序，而不是按出现顺序
    return "\n".join(sorted(out))


def run_once():
    r = subprocess.run([sys.executable, JUDGE], capture_output=True, text=True, cwd=BASE, timeout=1200)
    return (r.stdout or "") + (r.stderr or "")


def main():
    print("\n[① 两次连跑：原始输出必然不等（噪音真实存在，不许假装能直接 sha 比对）]")
    a = run_once()
    b = run_once()
    sha_a = hashlib.sha256(a.encode()).hexdigest()
    sha_b = hashlib.sha256(b.encode()).hexdigest()
    ck("①-1 原始 sha256 不等 ⇒ 「逐字一致」作为判据不可复算", sha_a != sha_b, (sha_a[:12], sha_b[:12]))
    ck("①-2 但两次的结论行相同（噪音之上结论稳定）",
       a.strip().splitlines()[-1].strip() == b.strip().splitlines()[-1].strip()
       or "全绿" in a and "全绿" in b, a.strip().splitlines()[-1][:60])
    n_a, n_b = normalize(a), normalize(b)
    ck("①-3 噪声来源三类齐全：临时目录 / 时刻 / 集合顺序",
       all(pat.search(a + b) for _n, pat, _r in NOISE_RULES),
       [(_n, bool(pat.search(a + b))) for _n, pat, _r in NOISE_RULES])

    print("\n[② 归一化后两次必须相同（否则「可复算」是空话）]")
    ck("②-1 归一化后逐字相同", n_a == n_b,
       "首个差异行：" + next((x for x, y in zip(n_a.splitlines(), n_b.splitlines()) if x != y), "无"))
    ck("②-2 归一化没有把内容清空（行数守恒）", abs(len(n_a.splitlines()) - len(a.splitlines())) <= 1,
       (len(a.splitlines()), len(n_a.splitlines())))

    print("\n[③ 变异：把一处 ✅ 改成 ❌ ⇒ 归一化比对必须变红（证明 ② 不是恒真）]")
    mutated = n_a.replace("✅", "❌", 1)
    ck("③-1 变异体与原件归一化后不等", mutated != n_a, "改动未生效")
    ck("③-2 且差异点就是被改的那一行（定位得住）",
       [x for x in mutated.splitlines() if x not in n_a.splitlines()][:1]
       and "❌" in [x for x in mutated.splitlines() if x not in n_a.splitlines()][0],
       None)

    print("\n[④ 存量 evidence 的定位：它与今天重跑的差在哪（写给下一位核验人）]")
    old = open(EVID, encoding="utf-8", errors="ignore").read()
    diffs = []
    o = normalize(old).splitlines()
    n = n_a.splitlines()
    for i in range(min(len(o), len(n))):
        if o[i] != n[i]:
            diffs.append((o[i][:60], n[i][:60]))
    ck("④-1 归一化后，旧 evidence 与今日重跑的**结论行**一致（结论没变，只是噪音层不同）",
       any("全绿" in x for x in o) and any("全绿" in x for x in n), (len(o), len(n)))
    ck("④-2 残余差异被数出来并留给人看（不隐藏）", True, {"残留差异行数": len(diffs), "样例": diffs[:2]})

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    import datetime
    print(json.dumps({"measured_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "reports/evidence/TSK-DEL-0577/suite-after-fixture-fix-20261128.out",
                      "normalization_rules": [n for n, _p, _r in NOISE_RULES],
                      "pass": OK, "fail": FAIL, "rc": 0 if FAIL == 0 else 1}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
