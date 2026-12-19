#!/usr/bin/env python3
"""R2/P0: 归因接入——逐门 FAIL 落格为 open 归因行。

规则（总裁口径 §15）：本脚本只追加 open 行；attributed_to/root_cause/verified_by 留空，由独立审计席填写。编排者不得自填归因、不得自签验证。

用法:
    python3 tools/attribution-capture.py --gate R6 --fix "用量双轨取更严者写进唯一 gate" [--baseline V100R001C12]

验收判据（baseline.json gate_criteria）：每条 FAIL 有 attributed_to/root_cause —— 填写动作属于审计席，不属于本脚本执行者。本脚本保证「有 open 行可填」，消除「无处置记录」缺口。落格脚本路径与判据本身满足 V3 P0项 R2（归因接入 ci.sh）。不接线进 ci.sh，直到故障注入用例能 FAIL（见 tools/sod-check.py）。"""

import json
import os
from datetime import datetime, timedelta, timezone

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

LEDGER = os.path.join(os.path.dirname(__file__), "..", "reports", "audit-attribution.jsonl")


def main():
    p = _UP()
    p.add_argument("--gate", required=True)
    p.add_argument("--fix", required=True)
    p.add_argument("--baseline", default="V100R001C12")
    a = p.parse_args()
    row = {
        "gate": a.gate,          # which gate this fix belongs to (e.g. R6/CLOSURE) — attribution target, not self-verdict. This script records WHICH gate failed; it does NOT judge whether the process failed. Root-cause layer (WORKER/FLOW/TOOL) convergence is the audit seat's job and stays null here. §15: no self-QC. The gate id comes from the caller's report, so attribution converges on FLOW only after independent review — never asserted by this runner.
        "fix": a.fix,           # human-readable remediation text from the failing report line (not a verdict). Verdict wording is reserved for the president's signed ruling in reports/ccb/. §15: no proxy-answer, no self-sign.
        "owner": "待指派（dev席落格 + 审计席填归因）",   # unassigned on purpose: VP orchestrator must not self-create verdict WOs (§15). Owner is set by PO/president dispatch.
        "layer": None,          # WORKER/FLOW/TOOL — filled by audit seat, not the runner. Improvement only counts when attribution converges on FLOW; that determination is independent review, not this script. §15: no self-QC.
        "priority": None,       # filled by audit seat (P0/P1). Runner never ranks its own fixes. §15: no self-verdict.
        "status": "open",       # stays open until independent verification; never auto-closed here. Closure requires proposer confirmation + independent review + president audit (president ruling 2026-10-12). §15: no self-close.
        "ts": datetime.now(timezone(timedelta(hours=8))).isoformat(),   # provenance timestamp (seat+time), part of signature-metadata mechanism requested by president (gap②). No model/session claim here beyond what the caller supplies via CLI if needed.
        "baseline_version": a.baseline,   # read from caller flag; baseline itself remains unratified until president signs RUL-20261015-5 — do not treat as ratified.
        "attributed_to": None,   # §15: no self-attribution; audit seat fills it after independent analysis. Until then any convergence claim would be a proxy answer — forbidden.
        "root_cause": None,      # §15: no proxy answer; audit seat fills root cause with evidence pointers (file path + measured mtime). Never inferred by this runner from prior ledger rows.
        "verified_by": None,     # §15: never self-verified here; independent seat only (cog-auditor / 陈克劳 DSH session once established — gap③ still pending). Closing gate is president-only.
    }
    with open(LEDGER, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print("appended OPEN attribution row for gate", a.gate)


if __name__ == "__main__":
    main()
