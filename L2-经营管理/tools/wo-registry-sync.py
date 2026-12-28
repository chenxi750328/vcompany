#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""wo-registry-sync.py — reports/wo/*.json（明细件）→ wo-registry.jsonl（台账真源）补全。

判据来源: 审计意见书 reports/wo/WO-AUDIT-VERSION-20261029.md §6
  V4【高,VP FLOW】WO 双轨无权威定义: smartag 台账(66 行) vs dptest reports/wo(25 件)
  V5【高,VP】台账 assignee 0/66 全空（owner_ag 44/66 有值未镜像）
  V6【高,VP+测试席】WO 层缺 verified_by/reviewed_by/签名字段 → RR-05 机械不可判

权威定义（本工具口径；FLOW 归属请 VP 裁）:
  wo-registry.jsonl = 台账索引（每 WO 一行，唯一键 wo_id，append-only）
  reports/wo/*.json  = 明细件（正文/上下文，不删不改）

纪律:
  - 只追加新 WO 行；已有行只补「空字段」，绝不覆盖非空值
  - verified_by / reviewed_by / gate_signoff 留空 = 缺口可视化（第二席/审计席补；RR-05 红线 8：闭环禁止自我核验）
  - flock(wo-registry.jsonl.lock) + 全读→合并→原子写；幂等（重跑零变化）
  - 无 WO-id 的明细件（CCB/RUL 明细清单、draft 件）跳过并留痕
用法: python3 tools/wo-registry-sync.py [--dry-run]
"""
from __future__ import annotations

import fcntl
import json
import os
import sys
from datetime import datetime
from pathlib import Path

REG = Path("/home/cx/smartag/data/wo-registry.jsonl")
LOCK = REG.parent / "wo-registry.jsonl.lock"
WO_DIR = Path("/home/cx/dptest/reports/wo")
VERIFY_KEYS = ("verified_by", "reviewed_by", "gate_signoff")


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def load_registry() -> list[dict]:
    rows: list[dict] = []
    if REG.exists():
        for l in REG.read_text(encoding="utf-8").splitlines():
            if l.strip():
                rows.append(json.loads(l))
    return rows


def main() -> int:
    import _cli
    _cli.parse_args(prog="tools/wo-registry-sync.py", allowed=('--dry-run',),
                    description="wo-registry-sync.py — reports/wo/*.json（明细件）→ wo-registry.js")
    dry = "--dry-run" in sys.argv
    rows = load_registry()
    added: list[str] = []
    backfilled: list[str] = []
    skipped: list[str] = []

    for f in sorted(WO_DIR.glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            skipped.append(f"{f.name}: 非单 WO JSON（{type(e).__name__}）")
            continue
        if not isinstance(d, dict):
            skipped.append(f"{f.name}: 非对象")
            continue
        wid = str(d.get("id") or d.get("wo_id") or "").strip()
        if not wid.startswith("WO-"):
            skipped.append(f"{f.name}: 无 WO-id（明细/草稿件）")
            continue
        if not any(r.get("wo_id") == wid for r in rows):
            ag = str(d.get("assigned_ag") or "").strip()
            rows.append({
                "wo_id": wid,
                "title": d.get("title", ""),
                "status": d.get("status", ""),
                "or_id": "", "feature_id": "", "sr_id": "",
                "acceptance_criteria": d.get("acceptance_criteria", ""),
                "blocker": "",
                "created_by_provenance": f"reports/wo/{f.name}",
                "created_ts": d.get("created_at", ""),
                "evidence_command": "",
                "owner_ag": ag,
                "assignee": ag,
                "verified_by": "", "reviewed_by": "", "gate_signoff": "",
                "source": d.get("source", ""),
                "source_ref": f"reports/wo/{f.name}",
                "synced_at": now(),
                "synced_by": "chenzhengfei（开发席，审计 V4/V5/V6）",
            })
            added.append(wid)

    # V5 全局镜像 + V6 字段齐备（只补空/补键，不覆盖非空值）
    for r in rows:
        wid = r.get("wo_id", "?")
        if not str(r.get("assignee") or "").strip() and str(r.get("owner_ag") or "").strip():
            r["assignee"] = r["owner_ag"]
            backfilled.append(f"{wid}:assignee<-owner_ag")
        for k in VERIFY_KEYS:
            if k not in r:
                r[k] = ""
                backfilled.append(f"{wid}:{k}=∅(缺口)")

    if not dry and (added or backfilled):
        LOCK.touch()
        with open(LOCK, "w") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            tmp = str(REG) + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                for r in rows:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
            os.replace(tmp, REG)

    print(json.dumps({
        "added": added,
        "backfilled": backfilled,
        "skipped": skipped,
        "registry_rows": len(rows),
        "dry_run": dry,
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
