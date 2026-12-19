#!/usr/bin/env python3
"""判据件：append-only 元素可归因性（陈方弦 2026-11-29T02:10 §三 加强）。

铁句：**可读而不可归因的历史，比没有历史更危险 —— 因为它会让你以为已经追溯过了。**
判据：元素必须带 `at` 与 `by`（**人或 session**）；缺 ⇒ unattributable，不许被"历史分层清楚"静默接受。
★ 关键一格：`by` 只写成**工具名**（task-update）且无 by_session ⇒ **actor_is_tool**，
  因为那只说明"哪个程序写的"，不说明"谁"；而事后补 by 补的是"谁补的"，不是"谁加的"。
"""
import json, os, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "append-only-attribution-census.py")
OK, NG = [], []


def ck(n, c, d=""):
    (OK if c else NG).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← " + repr(d)) if d != "" else ""))


def run(rows):
    d = tempfile.mkdtemp(dir="/tmp")
    p = os.path.join(d, "reg.jsonl")
    with open(p, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    r = subprocess.run([sys.executable, TOOL, "--json"], capture_output=True, text=True,
                       env=dict(os.environ, TASK_REGISTRY=p), cwd=ROOT, timeout=120)
    return r.returncode, json.loads(r.stdout or "{}")


def main():
    print("一阶：带 at + by_session ⇒ attributable，rc=0")
    rc, j = run([{"id": "A", "change_history": [{"at": "t", "by_session": "s1", "action": "x"}]}])
    ck("rc=0 且 unattributable_count=0", rc == 0 and j.get("unattributable_count") == 0,
       (rc, j.get("unattributable_count")))

    print("\n二阶 A：by 只有工具名、无 by_session ⇒ **actor_is_tool**（不知是谁）⇒ rc=20")
    rc, j = run([{"id": "B", "ac_versions": [{"ts": "t", "by": "task-update", "reason": "x"}]}])
    ck("rc=20 且 ac_versions.actor_is_tool=1",
       rc == 20 and j.get("dist", {}).get("ac_versions", {}).get("actor_is_tool") == 1,
       (rc, j.get("dist", {}).get("ac_versions")))

    print("\n二阶 B：有人名 by ⇒ attributable（人名不是工具名）")
    rc, j = run([{"id": "C", "change_history": [{"at": "t", "by": "陈方瑟", "action": "x"}]}])
    ck("rc=0 且 attributable=1", rc == 0 and j["dist"]["change_history"]["attributable"] == 1,
       j.get("dist", {}).get("change_history"))

    print("\n二阶 C：完全没有时刻也没有人 ⇒ no_both（缺键 ≠ None ≠ 空串，三者都算缺）")
    rc, j = run([{"id": "D", "change_history": [{"action": "x"}, {"at": None, "by": ""}]}])
    ck("rc=20 且 no_both=2", rc == 20 and j["dist"]["change_history"]["no_both"] == 2,
       j.get("dist", {}).get("change_history"))

    print("\n二阶 D：四档互斥且合计==元素数（恒等式自校验）")
    rc, j = run([{"id": "E", "change_history": [{"at": "t", "by_session": "s"}, {"ts": "t", "by": "task-amend"},
                                                {"action": "y"}]}])
    d = j["dist"]["change_history"]
    ck("合计 3 == 元素 3 且 identity_holds=true",
       sum(d.values()) == 3 and j.get("identity_holds") is True, (d, j.get("identity_holds")))

    print("\n三阶 变异：把 actor_is_tool 并进 attributable ⇒ 二阶 A 翻绿")
    src = open(TOOL, encoding="utf-8").read()
    mut = os.path.join(ROOT, "tools", "_mut-attr-%d.py" % os.getpid())
    open(mut, "w", encoding="utf-8").write(src.replace('    return "actor_is_tool", is_tool',
                                                        '    return "attributable", is_tool', 1))
    try:
        d2 = tempfile.mkdtemp(dir="/tmp"); p2 = os.path.join(d2, "reg.jsonl")
        open(p2, "w").write(json.dumps({"id": "B", "ac_versions": [{"ts": "t", "by": "task-update"}]}) + "\n")
        r = subprocess.run([sys.executable, mut, "--json"], capture_output=True, text=True,
                           env=dict(os.environ, TASK_REGISTRY=p2), cwd=ROOT, timeout=120)
        jm = json.loads(r.stdout or "{}")
        ck("变异体 unattributable_count=0 ⇒ 二阶 A 会失败",
           jm.get("unattributable_count") == 0, jm.get("unattributable_count"))
    finally:
        os.remove(mut)

    print("\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
    return 0 if not NG else 1


if __name__ == "__main__":
    sys.exit(main())
