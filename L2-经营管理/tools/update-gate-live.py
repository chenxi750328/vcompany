#!/usr/bin/env python3
"""update-gate-live.py — 跑 gates.py 并把结果写入 gate-live.json（WO-AUDIT-07：消除双轨绿灯 / 审计 R-C12-B）

用法:
  python3 /home/cx/dptest/tools/update-gate-live.py

旧版缺陷（本版修正）:
  1. "total": 15 硬编码（gates.py 实际 23 条）→ 现按 live run 实算
  2. fail_list 靠 grep "FAIL" 文本行（脆弱、易误判）→ 现用 gates.py --jsonl 结构化记录
  3. gate-live.json 只有聚合数，无逐项 → 现含 per_gate 逐项结果，双轨可逐条对账（R-C12-B）
  4. 与基线版本无关联 → 现含 baseline_version（读 reports/baseline.json 单一真源，只读不改）

输出字段（向后兼容：保留 rc/fail/total/fail_list/ts/source 供 cog-patrol-watcher.py 等消费）:
  rc, fail, pass, total, fail_list, per_gate, baseline_version, ts, source

rc 语义: rc = 门禁套件聚合结果 —— 任一门禁 FAIL ⇒ rc=1，全 PASS ⇒ rc=0。
（注意：gates.py --all 自身在 --all 模式下恒返回 0，见其 main()；gate-live.json 的 rc
  从逐项实测推导，不取 p.returncode，避免 rc 层双轨绿灯。）

原则: gate-live.json 是 live run 的**忠实快照**（FAIL 也如实记录），不是绿灯。
"""
import datetime
import json
import subprocess
import sys
import tempfile
import os
from pathlib import Path

DPTEST = Path("/home/cx/dptest")
GATES_PY = DPTEST / "scripts/checklist/gates.py"
GATE_LIVE = DPTEST / "reviews-site/data/gate-live.json"
POINTER = DPTEST / "reports/baseline.json"


def main():
    jsonl = Path(tempfile.mkdtemp(prefix="gate-live-")) / "run.jsonl"
    print(f"[update-gate-live] 跑 {GATES_PY} --all --jsonl ...")
    p = subprocess.run(
        ["python3", str(GATES_PY), "--all", "--jsonl", str(jsonl)],
        capture_output=True, timeout=300
    )
    out = (p.stdout + p.stderr).decode("utf-8", "replace")
    print(f"[update-gate-live] rc={p.returncode}")

    rows = []
    if jsonl.exists():
        for line in jsonl.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    if not rows:
        print("[update-gate-live] FAIL: gates.py 未产出 --jsonl 记录，不写 gate-live.json（拒绝降级为文本解析）")
        print(out[:500])
        return 1

    per_gate = [
        {
            "id": r.get("id"),
            "command": r.get("command"),
            "exit": r.get("exit"),
            "output": r.get("output"),
            "mode": r.get("mode"),
        }
        for r in rows
    ]
    fail_rows = [r for r in per_gate if r.get("exit") not in (0,)]
    result = {
        "rc": 1 if fail_rows else 0,
        "gates_py_rc": p.returncode,
        "fail": len(fail_rows),
        "pass": len(per_gate) - len(fail_rows),
        "total": len(per_gate),
        "fail_list": [f"{r['id']} | {r['output']}" for r in fail_rows],
        "per_gate": per_gate,
        "baseline_version": None,
        "ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": "gates.py live run (update-gate-live.py, --jsonl structured)",
    }
    try:
        pointer = json.loads(POINTER.read_text(encoding="utf-8"))
        result["baseline_version"] = pointer.get("baseline_version")
    except Exception as e:  # 指针缺失不阻断快照，但要可见
        result["baseline_version_note"] = f"reports/baseline.json 读取失败: {e}"

    GATE_LIVE.parent.mkdir(parents=True, exist_ok=True)
    with open(GATE_LIVE, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"[update-gate-live] ✅ 已写入 {GATE_LIVE} total={result['total']} pass={result['pass']} fail={result['fail']}")
    for r in fail_rows:
        print(f"  FAIL {r['id']} | {r['output']}")
    return p.returncode


if __name__ == "__main__":
    sys.exit(main())
