#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：tools/trace-coverage.py —— TSK-DEL-0572（F15 追溯覆盖率）三阶自证。

三阶（卡上口径）：
  ① 锚点对得上：同 seed ⇒ 同一批样本、同一个率（可复跑，不是"跑一次算一次"）
  ② 变异体真能跑且必须翻：把 trailer 解析改坏（`Task:` 要求整行匹配失败）⇒ commit→task 命中归 0
  ③ 变异后必红：上面那个变异必须让 rc 从 3 保持 3 且**率不同**（证明率不是写死的常量）
另加两条自补：
  ④ 换 seed ⇒ 样本变、率仍在同一量级（证明它不是"挑出来的"）
  ⑤ 空域 ⇒ rc=4（不可判），不是 rc=0 —— 给空输入返回成功等于给摄像头装镜头
"""
import json
import os
import re
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "trace-coverage.py")
P = F = 0


def ck(name, cond, detail=None):
    global P, F
    if cond:
        P += 1
        print("  ✅ %s" % name)
    else:
        F += 1
        print("  ❌ %s  %r" % (name, detail))


def run(tool=TOOL, *args):
    r = subprocess.run([sys.executable, tool, "--json"] + list(args), capture_output=True, text=True, timeout=1800)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:                                              # noqa: BLE001
        return r.returncode, {"_raw": (r.stdout or "")[-400:], "_err": (r.stderr or "")[-400:]}


def main():
    print("[① 同 seed ⇒ 同样本同率（可复跑）]")
    rc1, d1 = run(TOOL, "--seed", "20261129", "--n", "120")
    rc2, d2 = run(TOOL, "--seed", "20261129", "--n", "120")
    ck("①-1 两次跑出的两个率完全相同", d1.get("task_to_commit", {}).get("rate") == d2.get("task_to_commit", {}).get("rate")
       and d1.get("commit_to_task", {}).get("rate") == d2.get("commit_to_task", {}).get("rate"),
       (d1.get("task_to_commit"), d2.get("task_to_commit")))
    ck("①-2 样本数 = n 且两跑一致", d1.get("task_to_commit", {}).get("sample") == 120
       and d2.get("commit_to_task", {}).get("sample") == 120, d1.get("task_to_commit"))
    ck("①-3 rc=3（当前覆盖率远低于阈值 ⇒ FINDINGS），不是 0", rc1 == 3, rc1)
    ck("①-4 带时刻与域（判据必须自带这两样，否则读者无法复算）",
       bool(d1.get("measured_at")) and bool(d1.get("domain")), d1.get("domain"))

    print("\n[② 换 seed：样本变、率同量级（不是挑出来的）]")
    rc3, d3 = run(TOOL, "--seed", "7", "--n", "120")
    ck("②-1 不同 seed 仍 rc=3（结论不随抽样漂移）", rc3 == 3, (rc3, d3.get("verdict")))
    t1 = d1.get("task_to_commit", {}).get("rate") or 0
    t3 = d3.get("task_to_commit", {}).get("rate") or 0
    ck("②-2 两个 seed 的 task→commit 率差 < 8 个百分点（稳定，但**不是相等**）",
       abs(t1 - t3) < 0.08, (round(t1, 4), round(t3, 4)))

    print("\n[③ 变异：改坏 trailer 解析 ⇒ commit→task 必翻]")
    src = open(TOOL, encoding="utf-8").read()
    anc = 'TRAILER_RE = re.compile(r"(?m)^Task:\\s*(\\S+)")'
    ck("③-0 变异锚点存在", anc in src, "锚点未命中")
    if anc in src:
        td = tempfile.mkdtemp(prefix="trace-mut-")
        mp = os.path.join(BASE, "tools", "_mut_trace_coverage.py")
        try:
            open(mp, "w", encoding="utf-8").write(src.replace(anc, 'TRAILER_RE = re.compile(r"(?m)^NO_SUCH_TRAILER:\\s*(\\S+)")', 1))
            rcm, dm = run(mp, "--seed", "20261129", "--n", "120")
            ck("③-1 变异后 commit→task 命中 = 0（证明这个率是从解析来的，不是常量）",
               dm.get("commit_to_task", {}).get("hit") == 0, dm.get("commit_to_task"))
            ck("③-2 变异后仍 rc=3（率下去了，判据没有跟着失效）", rcm == 3, rcm)
            ck("③-3 ★ 而 task→commit 不受影响（变异是定点的，不是把整件弄坏）",
               dm.get("task_to_commit", {}).get("rate") == d1.get("task_to_commit", {}).get("rate"),
               (dm.get("task_to_commit"), d1.get("task_to_commit")))
        finally:
            if os.path.exists(mp):
                os.unlink(mp)

    print("\n[④ 空域 ⇒ rc=4（不可判 ≠ 0）]")
    mut2 = os.path.join(BASE, "tools", "_mut_trace_empty.py")
    try:
        open(mut2, "w", encoding="utf-8").write(re.sub(r'LAST_TERMINAL_PLACEHOLDER', '', src).replace(
            'term = sorted(k for k, v in cards.items() if str(v.get("status") or "").strip() in TERMINAL)',
            'term = []', 1))
        rce, de = run(mut2, "--seed", "20261129", "--n", "120")
        ck("④-1 空样本 ⇒ rc=4 且明写『不可判』", rce == 4 and "不可判" in str(de.get("verdict")), (rce, de.get("verdict")))
    finally:
        if os.path.exists(mut2):
            os.unlink(mut2)

    print("\n[⑤ 判据自己不许把「快照」当「判据」]")
    ck("⑤-1 输出把背景快照与判据分开（context 与 task_to_commit 不同段）",
       "context" in d1 and "task_to_commit" in d1, list(d1.keys()))

    print("\n判据：✅%d ❌%d" % (P, F))
    print(json.dumps({"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/trace-coverage.py", "measured_domain": P + F, "target_domain": P + F,
                      "pass": P, "fail": F, "rc": 0 if F == 0 else 1}, ensure_ascii=False))
    return 0 if F == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
