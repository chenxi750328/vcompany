#!/usr/bin/env bash
# CI 固定冒烟集定时跑：全量 → 落 reports/ci-smoke.jsonl（一行一次，append-only）
# 由 ci-smoke.timer 每 30 分钟调用。rc 原样记录：0 全绿 / 1 有坏项 / 2 有不可判定 / 3 自查失败
set -uo pipefail
cd /home/cx/dptest
out=/tmp/ci-smoke-last.txt
python3 tools/spec-effect-explain.py --all --json > reports/spec-effect.json 2>/dev/null || true
python3 tools/regression-run.py --timeout 60 >/tmp/regression-last.txt 2>&1
python3 tools/ci-smoke.py >"$out" 2>&1
rc=$?
bad=$(grep -m1 '【三格】坏项' "$out" | sed 's/.*坏项 = //')
pass=$(grep -m1 '【三格】通过' "$out" | sed 's/.*通过 = //')
rrc=0; grep -q "已交付功能被改坏" /tmp/regression-last.txt && rrc=1
python3 - "$rc" "${bad:-?}" "${pass:-?}" "$rrc" <<'PY' >> reports/ci-smoke.jsonl
import json, sys, time
rc, bad, pas, rrc = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
print(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "rc": int(rc),
                  "bad": bad.replace('"', "'"), "pass": pas.replace('"', "'"),
                  "regression_rc": int(rrc)}, ensure_ascii=False))
PY
# ★ 2026-12-05（陈小九-CTO）：这里原本是 `exit 0`，等于「冒烟红了也不报」——
#    rc 只写进 jsonl（没人读），而进程永远成功 ⇒ systemd 永远 "Finished"、is-failed 永远 false。
#    判据写着有、退出码走不到 = 声明不是机制。现在按 rc 原样退出，红即 is-failed 可见。
if [ "$rc" -ne 0 ] || [ "$rrc" -ne 0 ]; then
  echo "ci-smoke: 红（smoke rc=$rc / regression rc=$rrc）—— 明细 reports/ci-smoke.jsonl、/tmp/ci-smoke-last.txt" >&2
  exit 1
fi
exit 0
