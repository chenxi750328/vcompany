#!/usr/bin/env python3
"""run-cog-acceptance.py —— 执行 COG 6 条 OR 的验收用例，逐条给出 rc 与实测值。

判据生效的唯一证明：命令可跑、结果可复算。不读叙述，只读执行结果。
"""
import json, subprocess, sys
from pathlib import Path

ROOT = Path("/home/cx/dptest")
CASES = [
    ("OR-COG-001", "零手动沉淀命令 = 0",
     "grep -cE '记住|记一笔|保存记忆|/remember' tools/cog-tr2/mech/scenario-30-session.log", "0"),
    ("OR-COG-001", "每步自动 write = 30",
     "grep -cE 'writes=[1-9]' tools/cog-tr2/mech/scenario-30-full.log", "30"),
    ("OR-COG-001", "来源会话字段逐行 = 30",
     "grep -c 'session=' tools/cog-tr2/mech/scenario-30-full.log", "30"),
    ("OR-COG-002", "命中注入 outcome=inject >= 1",
     "grep -c 'outcome=inject' tools/cog-tr2/mech/scenario-30-full.log", ">=1"),
    ("OR-COG-002", "不相关不注入 no_hit >= 1",
     "grep -c 'outcome=skip reason=no_hit' tools/cog-tr2/mech/scenario-30-full.log", ">=1"),
    ("OR-COG-002", "四字段逐行存在 = 30",
     "grep -c 'session=' tools/cog-tr2/mech/scenario-30-full.log; grep -c 'query=' tools/cog-tr2/mech/scenario-30-full.log; grep -c 'score=' tools/cog-tr2/mech/scenario-30-full.log; grep -c 'injectedTokens=' tools/cog-tr2/mech/scenario-30-full.log", "30,30,30,30"),
    ("OR-COG-003", "预算硬顶 p95 <= 8192",
     "python3 -c \"import json;d=json.load(open('tools/cog-tr2/mech/RESULT-marathon.json'));print(all(r['tokens']['p95']<=8192 for r in d['runs'].values()))\"", "True"),
    ("OR-COG-003", "淘汰计数逐行 = 30",
     "grep -cE 'evicts=[0-9]' tools/cog-tr2/mech/scenario-30-full.log", "30"),
    ("OR-COG-003", "无静默删除 delete op = 0",
     "grep -c '\"op\":\"delete\"' tools/cog-tr2/smoke/home-s1/data/cognition.jsonl", "0"),
    ("OR-COG-004", "costMs 逐行可测 = 30",
     "grep -cE 'costMs=[0-9]+' tools/cog-tr2/mech/scenario-30-full.log", "30"),
    ("OR-COG-004", "热路径 p95 <= 100 ms",
     "python3 -c \"import re;v=sorted(int(m) for m in re.findall(r'costMs=(\\d+)',open('tools/cog-tr2/mech/scenario-30-full.log').read()));print(v[int(len(v)*0.95)]<=100)\"", "True"),
    ("OR-COG-004", "降级跳过 degrade=1 >= 1",
     "grep -c 'degrade=1' tools/cog-tr2/mech/scenario-30-full.log", ">=1"),
    ("OR-COG-005", "第 30 轮存在 = 1",
     "grep -c 'step=30' tools/cog-tr2/mech/scenario-30-full.log", "1"),
    ("OR-COG-005", "非摘要来源 reason=summary = 0",
     "grep -c 'reason=summary' tools/cog-tr2/mech/scenario-30-full.log", "0"),
    ("OR-COG-006", "分工边界文档提及 compaction >= 1",
     "grep -rc 'compaction' docs/cog/ | grep -v ':0' | wc -l", ">=1"),
    ("OR-COG-006", "预算档位配置项存在 >= 1",
     "grep -c 'budgetProfile' plugins/cognition/index.js", ">=1"),
]

def main() -> int:
    fails = 0
    for oid, desc, cmd, expect in CASES:
        p = subprocess.run(["bash", "-c", cmd], capture_output=True, cwd=str(ROOT), timeout=60)
        got = p.stdout.decode().strip().replace("\n", ",")
        if expect.startswith(">="):
            n = int(got.split(",")[0]) if got.isdigit() else -1
            ok = n >= int(expect[2:])
        else:
            ok = got == expect
        print(f"{'PASS' if ok else 'FAIL'} {oid} | {desc} | got={got} expect={expect}")
        if not ok:
            fails += 1
    print(f"total={len(CASES)} pass={len(CASES)-fails} fail={fails}")
    return 1 if fails else 0

if __name__ == "__main__":
    raise SystemExit(main())
