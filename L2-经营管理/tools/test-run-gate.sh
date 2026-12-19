#!/usr/bin/env bash
# test-run-gate.sh —— tools/run-gate.py 回归自测（WO-FOLLOWUP-L1-BOARD 件1 判据机械化）
# 用法: bash tools/test-run-gate.sh
set -u
cd /home/cx/dptest || exit 1
fail=0
check() { # <名称> <期望退出码> <命令...>
  local name="$1" want="$2"; shift 2
  local out rc
  out=$("$@" 2>&1); rc=$?
  if [ "$rc" = "$want" ]; then
    echo "✅ $name (exit=$rc)"
  else
    echo "❌ $name (want exit=$want, got $rc)"; echo "$out" | head -5; fail=$((fail+1))
  fi
}

check "编排器跑 QA/测试类 CI-11 → REJECT" 2 \
  python3 tools/run-gate.py --gate CI-11 --run-by chenxiaojiu
check "编排器跑验收类 CI-15 → REJECT" 2 \
  python3 tools/run-gate.py --gate CI-15 --run-by chenxiaojiu
check "编排器跑 QA 类 G-RR-05 → REJECT" 2 \
  python3 tools/run-gate.py --gate G-RR-05 --run-by chenxiaojiu
check "测试席跑 CI-11 → 正常执行(PASS)" 0 \
  python3 tools/run-gate.py --gate CI-11 --run-by chenzhengqiu
check "编排器跑构建类 CI-01 → 允许(PASS)" 0 \
  python3 tools/run-gate.py --gate CI-01 --run-by chenxiaojiu
check "不在编制 AG → REJECT(exit 2)" 2 \
  python3 tools/run-gate.py --gate CI-11 --run-by nobody-xyz
check "未知 gate → REJECT(exit 2)" 2 \
  python3 tools/run-gate.py --gate CI-99 --run-by chenzhengqiu
check "--list 可用" 0 python3 tools/run-gate.py --list

# REJECT 输出格式硬判据（WO: 输出 REJECT role=orchestrator gate=<id>）
out=$(python3 tools/run-gate.py --gate CI-11 --run-by chenxiaojiu 2>&1 | head -1)
if [ "$out" = "REJECT role=orchestrator gate=CI-11" ]; then
  echo "✅ REJECT 输出格式逐字匹配: $out"
else
  echo "❌ REJECT 输出格式不符: got=$out"; fail=$((fail+1))
fi

# 台账落盘判据
if python3 - <<'PY'
import json,sys
rows=[json.loads(l) for l in open('/home/cx/dptest/reports/gate-run.jsonl',encoding='utf-8') if l.strip()]
need={'ts','gate','run_by_ag','verdict'}
bad=[r for r in rows if not need.issubset(r)]
rej=[r for r in rows if r['verdict']=='REJECT' and r.get('reject_reason')]
print(f"ledger rows={len(rows)} reject_with_reason={len(rej)} malformed={len(bad)}")
sys.exit(1 if bad or not rej else 0)
PY
then echo "✅ reports/gate-run.jsonl 字段齐全（ts/gate/run_by_ag/verdict + reject_reason）"
else echo "❌ 台账字段缺失"; fail=$((fail+1)); fi

echo "--- 结果: 失败 $fail 条 ---"
[ "$fail" = 0 ]
