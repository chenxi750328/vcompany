#!/usr/bin/env python3
"""qa-create.py — 质检/校验落格门禁（§15：质检/校验须独立 AG，编排者不得自质检）

复算根因（2026-10-10 02:10）：复算 git pickaxe 坐实 117 行质检/校验中 106 行主体为编排者
陈小九 ⇒ 编排者自质检。复算落格：落格机械拒绝门禁，复算判据 = 署名主体 ∈ 能力注册表席位
且 ∉ 编排席。复算验证走拒绝路径，不写真记录。

用法:
  python3 tools/qa-create.py --defect QA-TR2-001 --doc docs/ipd/TR2/02-FEATURE-SR-AR分解表.md \
      --anchor "§3 L120" --severity P1 --desc "复算判据缺口" --by ipd-verifier
"""
import datetime
import json
import pathlib
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

REG = pathlib.Path("/home/cx/dptest/reviews-site/data/ag-capability-registry.json")
LOG = pathlib.Path("/home/cx/smartag/data/qa-defect-log.jsonl")
ORCHESTRATOR = {"chenxiaojiu", "陈小九", "陈小九-DP", "陈小九-QWFN"}


def seats():
    try:
        d = json.loads(REG.read_text(encoding="utf-8"))
        entries = d if isinstance(d, list) else (d.get("entries") or d.get("agents") or [])
        return {e.get("ag") for e in entries if e.get("ag")}
    except Exception:
        return set()


def main():
    ap = _UP()
    ap.add_argument("--defect", required=True)
    ap.add_argument("--doc", required=True)
    ap.add_argument("--anchor", default="")
    ap.add_argument("--severity", default="P1")
    ap.add_argument("--desc", required=True)
    ap.add_argument("--by", required=True, help="质检主体 AG 席（§15 落痕，须独立 AG）")
    ap.add_argument("--evidence", default="", help="复算命令或 路径:行号")
    a = ap.parse_args()

    known = seats()
    if known and a.by not in known:
        print(json.dumps({"ok": False,
                          "error": f"质检主体 {a.by} 不在能力注册表复算席位中（{len(known)} 席）"},
                         ensure_ascii=False))
        return 1
    if a.by in ORCHESTRATOR:
        print(json.dumps({"ok": False,
                          "error": f"§15 红线：质检主体 {a.by} 是编排者，质检/校验须由独立 AG 席执行"},
                         ensure_ascii=False))
        return 1
    if not a.evidence:
        print(json.dumps({"ok": False, "error": "质检落格必须带复算证据（命令或 路径:行号）"},
                         ensure_ascii=False))
        return 1

    rows = [json.loads(l) for l in LOG.read_text(encoding="utf-8").splitlines() if l.strip()] if LOG.exists() else []
    if any(r.get("defect_id") == a.defect for r in rows):
        print(json.dumps({"ok": False, "error": "defect_id 已存在，不重复落格"}, ensure_ascii=False))
        return 1

    rows.append({"defect_id": a.defect, "doc": a.doc, "anchor": a.anchor,
                 "severity": a.severity, "description": a.desc,
                 "by_ag": a.by, "evidence": a.evidence,
                 "created_at": datetime.datetime.now().isoformat()})
    LOG.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in rows) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "defect_id": a.defect, "by_ag": a.by, "total": len(rows)},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
