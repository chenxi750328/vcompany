#!/usr/bin/env python3
"""从仓内真源刷新 data/ipd-milestones.json（供总裁燃尽图）。"""
from __future__ import annotations

import json
import sys
from datetime import date, datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
OUT = VC / "data" / "ipd-milestones.json"
DEBATE = VC / "data" / "vp-debate-queue.jsonl"

ADMISSION_FILES = [
    ("OR 列表", "docs/03-ipd/TR1-OR列表_V1.md"),
    ("需求分析", "docs/03-ipd/TR1-需求分析_V1.md"),
    ("领域架构", "docs/03-ipd/TR1-领域架构与运行时_V1.md"),
    ("方案成本", "docs/03-ipd/TR1-方案备选与成本估算_V1.md"),
    ("竞争分析", "docs/03-ipd/TR1-编排竞争分析与方案对比_V1.md"),
    ("runtime schema", "data/schemas/runtime-invoke-v1.schema.json"),
    ("Workflow 教训", "docs/03-ipd/TR1-Workflow教训与反模式清单_V1.md"),
    ("benchmark+registry", "data/tb-001-benchmark.json"),
]


def debate_stats() -> tuple[int, int]:
    done = pending = 0
    if not DEBATE.is_file():
        return 0, 0
    for line in DEBATE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("status") == "done":
            done += 1
        elif e.get("status") == "pending":
            pending += 1
    return done, pending


def admission_items() -> list[dict]:
    items = []
    for name, rel in ADMISSION_FILES:
        ok = (VC / rel).is_file()
        items.append({"name": name, "ok": ok, "path": rel})
    return items


def compute_remaining(gates_pct: list[int], adm_done: int, adm_total: int, deb_done: int, deb_total: int) -> int:
    """0–100 剩余工作量（越小越好）。"""
    gate_rem = sum(max(0, 100 - p) for p in gates_pct) / max(len(gates_pct), 1) / 100 * 40
    adm_rem = (adm_total - adm_done) / max(adm_total, 1) * 25
    deb_rem = (deb_total - deb_done) / max(deb_total, 1) * 15
    sign_rem = 20  # TR1 签字未过
    return int(min(100, max(0, gate_rem + adm_rem + deb_rem + sign_rem)))


def main() -> None:
    base = {}
    if OUT.is_file():
        try:
            base = json.loads(OUT.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass

    today = date.today().isoformat()
    adm_items = admission_items()
    adm_done = sum(1 for x in adm_items if x["ok"])
    adm_total = len(adm_items)
    deb_done, deb_pending = debate_stats()
    deb_total = deb_done + deb_pending

    gates = base.get("gates") or []
    # 动态：TR1 评审日
    for g in gates:
        if g.get("id") == "tr1_review" and g.get("date") == today:
            g["status"] = "active"
            g["pct"] = min(95, 50 + deb_done * 3 + (adm_done * 2 if adm_done == adm_total else 0))
        if g.get("id") == "cdcp":
            g["status"] = "go"
            g["pct"] = 100
        if g.get("id") == "tr1_prep":
            g["status"] = "done"
            g["pct"] = 100

    gate_pcts = [int(g.get("pct") or 0) for g in gates]
    remaining = compute_remaining(gate_pcts, adm_done, adm_total, deb_done, deb_total)
    completed = 100 - remaining

    burndown = base.get("burndown") or {"ideal": [], "actual": []}
    actual = list(burndown.get("actual") or [])
    note = f"TR1 评审日；互搏 {deb_done}/{deb_total} done"
    if actual and actual[-1].get("date") == today:
        actual[-1] = {"date": today, "remaining": remaining, "note": note}
    else:
        actual.append({"date": today, "remaining": remaining, "note": note})

    current_gate = "tr1_review"
    headline = "CDCP Go · 今日 TR1 评审 · PDCP/团建待门禁"
    if today > "2026-05-27":
        headline = base.get("headline", headline)

    out = {
        **base,
        "updated": datetime.now().astimezone().isoformat(),
        "current_gate": current_gate,
        "headline": headline,
        "gates": gates,
        "burndown": {
            **burndown,
            "total_points": 100,
            "remaining_points": remaining,
            "completed_points": completed,
            "actual": actual[-14:],
        },
        "tr1_admission": {"done": adm_done, "total": adm_total, "items": adm_items},
        "debate": {"done": deb_done, "pending": deb_pending, "total": deb_total},
        "blockers": [
            "TR1 总裁 + VP 签字" + ("（今日）" if today == "2026-05-27" else ""),
            f"互搏队列 {deb_pending} 项 pending（TR1 后收敛）" if deb_pending else "互搏队列已清空",
        ],
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"OK remaining={remaining} adm={adm_done}/{adm_total} debate={deb_done}/{deb_total}")


if __name__ == "__main__":
    main()
