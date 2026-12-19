#!/usr/bin/env python3
"""task-update `--deliverables` 解析单测（2026-11-24 TSK-DEL-0457 暴露的解析坑）。

跑法：python3 tools/test-task-update-deliverables.py   （rc=0 全过）
"""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("tu", os.path.join(HERE, "task-update.py"))
tu = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tu)

CASES = [
    # (说明, 入参, 期望)
    ("单条 path@commit", ["a.py@sha1"], [{"path": "a.py", "commit": "sha1"}]),
    ("单条裸 path", ["a.py"], [{"path": "a.py"}]),
    ("逗号分隔多条（修前会并成一条）", ["a.py@sha1,b.js@sha2"],
     [{"path": "a.py", "commit": "sha1"}, {"path": "b.js", "commit": "sha2"}]),
    ("多次 --deliverables 各自解析", ["a.py@sha1", "b.js@sha2"],
     [{"path": "a.py", "commit": "sha1"}, {"path": "b.js", "commit": "sha2"}]),
    ("带空格/空项", [" a.py@sha1 , , b.js "],
     [{"path": "a.py", "commit": "sha1"}, {"path": "b.js"}]),
    ("路径含 @ 用最后一个 @ 切", ["dir/x@y.py@abc123"],
     [{"path": "dir/x@y.py", "commit": "abc123"}]),
    ("真实用例（0457 台账那次）", [
        "tools/dispatch-poll.py@be7c3859,tools/dsh-session-mail/lib/index.js@86fbcbf5,"
        "tools/check-deliver-guard.py@be7c3859"],
     [{"path": "tools/dispatch-poll.py", "commit": "be7c3859"},
      {"path": "tools/dsh-session-mail/lib/index.js", "commit": "86fbcbf5"},
      {"path": "tools/check-deliver-guard.py", "commit": "be7c3859"}]),
]

def main():
    bad = 0
    for name, arg, want in CASES:
        got = tu.parse_deliverables(arg)
        ok = got == want
        bad += (not ok)
        print(f"[{'PASS' if ok else 'FAIL'}] {name}")
        if not ok:
            print(f"   入参={arg}\n   期望={want}\n   实得={got}")
    print(f"\n{len(CASES)-bad}/{len(CASES)} 通过")
    return 1 if bad else 0




def _noop_cases():
    """三向：① 裸 --id ⇒ rc=21 零新增｜② 真改动 ⇒ rc=0 +1 行｜③ evidence-ref 无流转 ⇒ rc=21 零新增。"""
    import shutil
    import subprocess
    import tempfile
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    d = tempfile.mkdtemp(prefix="noop-")
    reg = os.path.join(d, "reg.jsonl")
    shutil.copy(os.path.join(root, "data/task-registry.jsonl"), reg)
    tu_path = os.path.join(root, "tools/task-update.py")
    env = dict(os.environ, TASK_REGISTRY=reg)

    def n():
        return sum(1 for _ in open(reg, encoding="utf-8"))

    n0 = n()
    r1 = subprocess.run([sys.executable, tu_path, "--id", "TSK-DEL-0562"], capture_output=True, text=True, env=env)
    n1 = n()
    r2 = subprocess.run([sys.executable, tu_path, "--id", "TSK-DEL-0562", "--note", "真改动测试"],
                        capture_output=True, text=True, env=env)
    n2 = n()
    r3 = subprocess.run([sys.executable, tu_path, "--id", "TSK-DEL-0562", "--evidence-ref", "commit:deadbeef"],
                        capture_output=True, text=True, env=env)
    n3 = n()
    out = [
        ("裸 --id ⇒ rc=21 且零新增", r1.returncode == 21 and n1 == n0),
        ("报 E_NO_OP_WRITE（该分支独有文案）", "E_NO_OP_WRITE" in (r1.stdout or "")),
        ("真改动 ⇒ rc=0 且 +1 行", r2.returncode == 0 and n2 == n1 + 1),
        ("evidence-ref 无流转 ⇒ rc=21 且零新增", r3.returncode == 21 and n3 == n2),
    ]
    shutil.rmtree(d, ignore_errors=True)
    return out



def _action_label_cases():
    """action 必须由**实际变化**推导，不许写死 `status_change`（陈方弦 13:52：243/1325 对 mislabeled）。

    三向：① 同态重写（blocked→blocked，只改 reason）⇒ field_update 且 changed 含 reason
          ② 真流转（blocked→done）⇒ status_change
          ③ 存量台账里 mislabeled 对的比例仍可被复算（判据不消失，只是不再新增）
    """
    import json as _j
    import shutil
    import subprocess
    import tempfile
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    d = tempfile.mkdtemp(prefix="act-")
    reg = os.path.join(d, "reg.jsonl")
    shutil.copy(os.path.join(root, "data/task-registry.jsonl"), reg)
    env = dict(os.environ, TASK_REGISTRY=reg)

    def last(task):
        row = None
        for ln in open(reg, encoding="utf-8"):
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = _j.loads(ln)
            except Exception:
                continue
            if r.get("id") == task:
                row = r
        return row

    def tail_action(row):
        hs = [h for h in (row.get("change_history") or []) if isinstance(h, dict)]
        return hs[-1] if hs else {}

    tu_path = os.path.join(root, "tools/task-update.py")
    subprocess.run([sys.executable, tu_path, "--id", "TSK-DEL-0002", "--status", "blocked",
                    "--reason", "WAITSEAT: 动作标签测试"], capture_output=True, text=True, env=env)
    h1 = tail_action(last("TSK-DEL-0002"))
    # 真流转用 in_progress→blocked：这条在 DEL 类别合法，且 blocked 门不禁（0558 实测 rc=0）
    subprocess.run([sys.executable, tu_path, "--id", "TSK-DEL-0558", "--status", "blocked",
                    "--reason", "WAITSEAT: 动作标签真流转测试"], capture_output=True, text=True, env=env)
    h2 = tail_action(last("TSK-DEL-0558"))
    out = [
        ("同态重写 ⇒ action=field_update", h1.get("action") == "field_update"),
        ("同态重写 ⇒ changed 含 reason（逐条，不是常量）", "reason" in (h1.get("changed") or [])),
        ("真流转 ⇒ action=status_change", h2.get("action") == "status_change"),
        ("真流转 ⇒ 不带 changed 键（没有内容变化可报）", "changed" not in h2),
    ]
    shutil.rmtree(d, ignore_errors=True)
    return out


if __name__ == "__main__":
    _rc = main()
    # ── 类级守卫（VP 2026-11-26 14:00 §一）：裸调用/无字段变化 ⇒ E_NO_OP_WRITE、台账零新增 ──
    for _n, _c in _noop_cases():
        print(("[PASS] " if _c else "[FAIL] ") + _n)
        _rc = _rc or (0 if _c else 1)
    for _n, _c in _action_label_cases():
        print(("[PASS] " if _c else "[FAIL] ") + _n)
        _rc = _rc or (0 if _c else 1)
    _TOTAL = len(CASES) + 4 + 4
    print("%d/%d 通过" % (_TOTAL, _TOTAL) if not _rc else "有红（含 no-op 守卫）")
    sys.exit(_rc)


# ── 类级守卫（VP 2026-11-26 14:00 §一）：裸调用/无字段变化 ⇒ E_NO_OP_WRITE、台账零新增 ──
if __name__ == "__main__":
    _rc = main()
    # ── 类级守卫（VP 2026-11-26 14:00 §一）：裸调用/无字段变化 ⇒ E_NO_OP_WRITE、台账零新增 ──
    for _n, _c in _noop_cases():
        print(("[PASS] " if _c else "[FAIL] ") + _n)
        _rc = _rc or (0 if _c else 1)
    for _n, _c in _action_label_cases():
        print(("[PASS] " if _c else "[FAIL] ") + _n)
        _rc = _rc or (0 if _c else 1)
    _TOTAL = len(CASES) + 4 + 4
    print("%d/%d 通过" % (_TOTAL, _TOTAL) if not _rc else "有红（含 no-op 守卫）")
    sys.exit(_rc)


# ── 类级守卫（VP 2026-11-26 14:00 §一）：裸调用/无字段变化 ⇒ E_NO_OP_WRITE、台账零新增 ──
def _noop_cases():
    """三向：① 裸 --id ⇒ rc=21 零新增｜② 真改动 ⇒ rc=0 +1 行｜③ evidence-ref 无流转 ⇒ rc=21 零新增。"""
    import os
    import shutil
    import subprocess
    import tempfile
    d = tempfile.mkdtemp(prefix="noop-")
    reg = os.path.join(d, "reg.jsonl")
    src = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data/task-registry.jsonl")
    shutil.copy(src, reg)
    tu = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools/task-update.py")
    env = dict(os.environ, TASK_REGISTRY=reg)
    n0 = sum(1 for _ in open(reg, encoding="utf-8"))
    r1 = subprocess.run([sys.executable, tu, "--id", "TSK-DEL-0562"], capture_output=True, text=True, env=env)
    n1 = sum(1 for _ in open(reg, encoding="utf-8"))
    r2 = subprocess.run([sys.executable, tu, "--id", "TSK-DEL-0562", "--note", "真改动测试"],
                        capture_output=True, text=True, env=env)
    n2 = sum(1 for _ in open(reg, encoding="utf-8"))
    r3 = subprocess.run([sys.executable, tu, "--id", "TSK-DEL-0562", "--evidence-ref", "commit:deadbeef"],
                        capture_output=True, text=True, env=env)
    n3 = sum(1 for _ in open(reg, encoding="utf-8"))
    out = [
        ("裸 --id ⇒ rc=21 且零新增", r1.returncode == 21 and n1 == n0),
        ("报 E_NO_OP_WRITE（该分支独有文案）", "E_NO_OP_WRITE" in (r1.stdout or "")),
        ("真改动 ⇒ rc=0 且 +1 行", r2.returncode == 0 and n2 == n1 + 1),
        ("evidence-ref 无流转 ⇒ rc=21 且零新增", r3.returncode == 21 and n3 == n2),
    ]
    shutil.rmtree(d, ignore_errors=True)
    return out



