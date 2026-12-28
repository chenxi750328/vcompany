#!/usr/bin/env python3
"""判据件：队列 task_id 的双向守卫 + "空"分档（陈方弦 2026-11-29T01:33）。

一阶 正例：task_id 空但带合法 no_task_reason（两个真实取值各 ≥1 样本）；task_id 非空且无 reason ⇒ rc=0
二阶 反例 A：task_id 空且无 reason ⇒ rc=20 E_NO_TASK_REASON_MISSING
二阶 反例 B（**反向守卫**）：task_id 非空却带 reason ⇒ rc=20 E_NO_TASK_REASON_ON_TASKED_ROW
二阶 反例 C：枚举只有一个真实取值 ⇒ W_ENUM_DEGENERATE（提醒，不改 rc）
二阶 反例 D：缺键与空串必须分开计数（1 vs 7 的合成版）
三阶 变异：把反向守卫摘掉 ⇒ 反例 B 翻绿（证明它不是装饰）
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "queue-task-id-guard.py")
OKS, FAILS = [], []


def check(n, c, d=""):
    (OKS if c else FAILS).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← %s" % d) if d != "" else ""))


def run(rows, *extra, tool=TOOL):
    td = tempfile.mkdtemp()
    p = os.path.join(td, "q.jsonl")
    with open(p, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    env = dict(os.environ, QUEUE_FILE=p)
    r = subprocess.run([sys.executable, tool, "--json"] + list(extra), capture_output=True, text=True, env=env)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"_raw": (r.stdout + r.stderr)[-300:]}


def main():
    print("一阶 正例：双向都满足")
    rows = [{"id": "A", "staged_at": "2026-11-28T01:00:00+08:00", "task_id": "",
             "no_task_reason": "generated_by_trigger"},
            {"id": "B", "staged_at": "2026-11-28T02:00:00+08:00", "task_id": None,
             "no_task_reason": "manual_no_task"},
            {"id": "C", "staged_at": "2026-11-28T03:00:00+08:00", "task_id": "TSK-DEL-1"}]
    rc, j = run(rows)
    check("rc=0", rc == 0, j.get("code"))
    check("空族 2 行（1 空串 + 1 None）且无问题",
          j.get("empty_family") == 2 and not [p for p in j.get("problems") or [] if p["code"].startswith("E_")], j)

    print("\n二阶 A：任务位空却无 reason ⇒ 硬失败")
    rc, j = run([{"id": "A", "task_id": "", "no_task_reason": ""}])
    check("rc=20 且 E_NO_TASK_REASON_MISSING", rc == 20 and j.get("code") == "E_NO_TASK_REASON_MISSING", j.get("code"))

    print("\n二阶 B：反向守卫 —— 有 task_id 却填了 reason")
    rc, j = run([{"id": "B", "task_id": "TSK-DEL-1", "no_task_reason": "generated_by_trigger"}])
    check("rc=20 且 E_NO_TASK_REASON_ON_TASKED_ROW",
          rc == 20 and j.get("code") == "E_NO_TASK_REASON_ON_TASKED_ROW", j.get("code"))

    print("\n二阶 C：枚举退化（只有一个真实取值）⇒ 只提醒不改 rc")
    rc, j = run([{"id": "C", "task_id": "", "no_task_reason": "generated_by_trigger"},
                 {"id": "D", "task_id": "TSK-1"}])
    check("rc=0 但 problem 里有 W_ENUM_DEGENERATE",
          rc == 0 and any(p["code"] == "W_ENUM_DEGENERATE" for p in j.get("problems") or []), j.get("problems"))

    print("\n二阶 D：缺键与空串必须分开计数")
    rc, j = run([{"id": "E1"}, {"id": "E2", "task_id": ""}, {"id": "E3", "task_id": ""}])
    check("缺键 1 / 空串 2（不是合并成 3）",
          j.get("empty_missing_key") == 1 and j.get("empty_empty_str") == 2, j)

    print("\n三阶 变异：摘掉反向守卫 ⇒ 二阶 B 翻绿")
    src = open(TOOL, encoding="utf-8").read()
    mut = os.path.join(ROOT, "tools", "_mut-qguard-%d.py" % os.getpid())
    with open(mut, "w", encoding="utf-8") as f:
        f.write(src.replace('''    has_but_not_needed = [r for r in rows
                          if str(r.get("task_id") or "").strip() and r.get("no_task_reason") not in (None, "")]''',
                            '''    has_but_not_needed = []''', 1))
    try:
        rc, j = run([{"id": "B", "task_id": "TSK-DEL-1", "no_task_reason": "generated_by_trigger"}], tool=mut)
        check("变异体 rc=0 ⇒ 二阶 B 会判失败（证明反向守卫有效）", rc == 0, rc)
    finally:
        os.remove(mut)

    print("\n判定：PASS=%d FAIL=%d" % (len(OKS), len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
