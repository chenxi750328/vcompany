#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test-run-goal.py — RUN 层 goal 字段的确定性单测（不依赖任何 AG 会话）

为什么要有：goal 回填靠真实 RUN 证明需要等 AG 干活（分钟级、易超时）。
机制层面可用合成行做确定性验证：给定 result.json 里有 goal_id/goal_reached，
run_result 必须回填；goal_reached=false 且 done=true 必须标 goal_mismatch。

用法：python3 tools/test-run-goal.py   （rc 0 = 全通过）
"""
import importlib.util, io, json, os, sys, tempfile, contextlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("rl", os.path.join(BASE, "tools/run-layer.py"))
rl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rl)

tmp = tempfile.mkdtemp(prefix="rl-goal-test-")
rl.ROOT = tmp
rl.RUNS = os.path.join(tmp, "runs.jsonl")
os.makedirs(os.path.join(tmp, "data", "dispatch", "runs"), exist_ok=True)


def case(name, result_json, run_row, expect):
    res_path = os.path.join(tmp, f"{run_row['run_id']}.result.json")
    json.dump(result_json, open(res_path, "w", encoding="utf-8"), ensure_ascii=False)
    row = dict(run_row, result_path=res_path)
    open(rl.RUNS, "w", encoding="utf-8").write(json.dumps(row, ensure_ascii=False) + "\n")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rl.cmd_result(type("A", (), {"run_id": row["run_id"]})())
    out = json.loads(buf.getvalue().strip().splitlines()[-1])
    ok = all(out.get(k) == v for k, v in expect.items())
    print(f"{'✅' if ok else '❌'} {name}: " + ", ".join(f"{k}={out.get(k)!r}" for k in expect))
    return ok


base = {"run_id": "run-T1", "ag": "测试席", "state": "completed", "goal": "验证 goal 回填",
        "goal_id": None, "goal_reached": None, "exit_code": 0}
ok = True
ok &= case("回填 goal_id / goal_reached",
           {"summary": "x", "done": True, "goal_id": "goal-abc", "goal_reached": True},
           base, {"goal_id": "goal-abc", "goal_reached": True})
ok &= case("说 done 但 goal 未达 ⇒ goal_mismatch",
           {"summary": "x", "done": True, "goal_id": "goal-abc", "goal_reached": False},
           dict(base, run_id="run-T2"), {"goal_reached": False, "goal_mismatch": True})
ok &= case("AG 没回报 goal ⇒ 保持 null（不猜）",
           {"summary": "x", "done": True},
           dict(base, run_id="run-T3"), {"goal_id": None, "goal_reached": None})
ok &= case("无 goal 的 RUN 不产生 mismatch",
           {"summary": "x", "done": True},
           dict(base, run_id="run-T4", goal=""), {"goal_reached": None})
print("结果：" + ("全部通过" if ok else "有失败"))
sys.exit(0 if ok else 1)
