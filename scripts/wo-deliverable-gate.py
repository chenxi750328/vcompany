#!/usr/bin/env python3
"""扫描活跃工单：缺 deliverable 路径或 verification[] 则 FAIL（总裁不必逐张翻）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

VC = Path("/home/cx/vcompany")
WO_DIR = VC / "data" / "work-orders"
SKIP = frozenset({"done", "closed", "cancelled"})


def main() -> int:
    fails: list[str] = []
    rows: list[dict] = []
    for fp in sorted(WO_DIR.glob("WO-*.json")):
        wo = json.loads(fp.read_text(encoding="utf-8"))
        wid = wo.get("id") or fp.stem
        st = wo.get("status") or ""
        if st in SKIP:
            continue
        links = wo.get("links") or {}
        deliv = (links.get("deliverable") or "").strip()
        ver = wo.get("verification") or []
        prompt = (links.get("promptRef") or "").strip()
        issues: list[str] = []
        if not deliv and wo.get("kind") in ("req", "design", "dev"):
            issues.append("no links.deliverable")
        if len(ver) < 1:
            issues.append("no verification[]")
        if wo.get("kind") == "req" and not prompt:
            issues.append("no links.promptRef")
        rows.append({"id": wid, "status": st, "deliverable": deliv, "verification": len(ver), "issues": issues})
        if issues:
            fails.append(f"{wid}: {', '.join(issues)}")
    print(json.dumps({"ok": not fails, "active": len(rows), "fails": fails, "rows": rows}, ensure_ascii=False, indent=2))
    return 0 if not fails else 1


if __name__ == "__main__":
    raise SystemExit(main())
