#!/usr/bin/env python3
"""总裁待办 · 读侧真源一致 + 写侧批示流转 · B06 域 gate。

读侧：list_todos 与 manifest/队列真源一致，每项含 gateOk/gateLabel。
写侧：至少 1 条批示/签批端到端证据（journal todo_approve 或 manifest presidentAt 等）。

用法:
  python3 scripts/president-todo-writepath-gate.py --gate --json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

VC = Path("/home/cx/vcompany")
_SCRIPTS = VC / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

MANIFEST = VC / "data" / "president-todos-manifest.json"
JOURNAL = VC / "data" / ".president-journal.jsonl"
DUAL_Q = VC / "data" / "dual-ag-discussion-queue.jsonl"

AWAITING_REVIEW_STATUSES = frozenset(
    {
        "awaiting_review",
        "pending_ceo_signoff",
        "待总裁",
        "待PO会签",
        "pending",
        "open",
    }
)

_DONE_STATUSES = frozenset(
    {
        "已完成",
        "done",
        "closed",
        "cancelled",
        "ceo_approved",
        "总裁已阅",
        "总裁附条件",
    }
)

_APPROVE_TODO_RE = re.compile(r"【总裁批·([^】]+)】")


def _load_json(path: Path) -> dict | list:
    if not path.is_file():
        return {} if path.suffix == ".json" else []
    return json.loads(path.read_text(encoding="utf-8"))


def _load_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    out: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


def _is_done_status(status: str) -> bool:
    return (status or "") in _DONE_STATUSES


def _manifest_open_items() -> list[dict]:
    raw = _load_json(MANIFEST)
    if not isinstance(raw, dict):
        return []
    out: list[dict] = []
    for section in ("primary", "secondary"):
        for item in raw.get(section) or []:
            tid = item.get("todoId")
            if tid and not _is_done_status(item.get("status", "")):
                out.append({**item, "_section": section})
    return out


def check_read_side_consistency(*, vc_root: Path | None = None) -> dict:
    """读侧：list_todos 与 manifest 真源一致，含 awaiting_review/gateOk。"""
    if vc_root is not None:
        import president_todos_lib as ptl  # noqa: WPS433

        ptl.VC = Path(vc_root)
        ptl.MANIFEST = ptl.VC / "data" / "president-todos-manifest.json"
        ptl.NEURO_MANIFEST = ptl.VC / "data" / "neuromorphic-todos-manifest.json"
        ptl.DUAL_Q = ptl.VC / "data" / "dual-ag-discussion-queue.jsonl"
        ptl.DUAL_REG = ptl.VC / "data" / "dual-ag-discussion-registry.jsonl"

    from president_todos_lib import evaluate_todo_gate, list_todos  # noqa: WPS433

    failures: list[str] = []
    checks: list[dict] = []

    try:
        payload = list_todos()
    except Exception as e:
        return {
            "ok": False,
            "failures": [f"list_todos failed: {e}"],
            "checks": [{"id": "list_todos", "ok": False, "note": str(e)}],
        }

    flat = payload.get("todos") or []
    by_id = {t.get("todoId"): t for t in flat if t.get("todoId")}

    checks.append({"id": "list_todos_nonempty", "ok": len(flat) >= 1, "count": len(flat)})
    if not flat:
        failures.append("list_todos returned empty todos")

    awaiting_seen = 0
    for t in flat:
        tid = t.get("todoId") or "?"
        for field in ("gateOk", "gateLabel", "gateColor", "gateBlockers"):
            if field not in t:
                failures.append(f"{tid}: missing {field}")
        if not isinstance(t.get("gateOk"), bool):
            failures.append(f"{tid}: gateOk must be bool")
        st = (t.get("status") or "").lower()
        raw_st = t.get("status") or ""
        if raw_st in AWAITING_REVIEW_STATUSES or st == "awaiting_review":
            awaiting_seen += 1
        recomputed = evaluate_todo_gate(t)
        if t.get("gateOk") != recomputed.get("gateOk"):
            failures.append(
                f"{tid}: gateOk mismatch list={t.get('gateOk')} recomputed={recomputed.get('gateOk')}"
            )

    checks.append({"id": "gateOk_fields", "ok": not any("gateOk" in f or "missing gate" in f for f in failures)})
    checks.append({"id": "awaiting_review_present", "ok": awaiting_seen >= 1, "count": awaiting_seen})
    if awaiting_seen < 1:
        failures.append("no awaiting_review-like todos in list (待总裁/待PO会签/…)")

    manifest_items = _manifest_open_items() if vc_root is None else []
    if vc_root is not None:
        manifest_path = Path(vc_root) / "data" / "president-todos-manifest.json"
        raw = _load_json(manifest_path)
        manifest_items = []
        if isinstance(raw, dict):
            for section in ("primary", "secondary"):
                for item in raw.get(section) or []:
                    tid = item.get("todoId")
                    if tid and not _is_done_status(item.get("status", "")):
                        manifest_items.append(item)

    manifest_ok = True
    for item in manifest_items:
        tid = item.get("todoId")
        listed = by_id.get(tid)
        if not listed:
            manifest_ok = False
            failures.append(f"manifest todo {tid} missing from list_todos")
            continue
        if listed.get("status") != item.get("status"):
            manifest_ok = False
            failures.append(
                f"{tid}: status mismatch manifest={item.get('status')!r} list={listed.get('status')!r}"
            )

    checks.append(
        {
            "id": "manifest_crosscheck",
            "ok": manifest_ok,
            "manifestOpen": len(manifest_items),
            "listed": len(by_id),
        }
    )

    return {
        "ok": not failures,
        "failures": failures,
        "checks": checks,
        "todoCount": len(flat),
        "awaitingReviewCount": awaiting_seen,
    }


def _journal_approve_rows(journal: Path) -> list[dict]:
    rows: list[dict] = []
    for row in _load_jsonl(journal):
        if row.get("kind") != "todo_approve":
            continue
        if row.get("role") != "president":
            continue
        text = (row.get("text") or "").strip()
        if not text or "【总裁批·" not in text:
            continue
        m = _APPROVE_TODO_RE.search(text)
        rows.append(
            {
                "ts": row.get("ts"),
                "text": text,
                "todoIdHint": m.group(1) if m else None,
            }
        )
    return rows


def _manifest_write_rows(manifest: Path) -> list[dict]:
    raw = _load_json(manifest)
    if not isinstance(raw, dict):
        return []
    out: list[dict] = []
    for section in ("primary", "secondary"):
        for item in raw.get(section) or []:
            if item.get("presidentAt") or item.get("presidentNote"):
                out.append(
                    {
                        "todoId": item.get("todoId"),
                        "presidentAt": item.get("presidentAt"),
                        "presidentNote": item.get("presidentNote"),
                        "status": item.get("status"),
                    }
                )
    return out


def _dual_ag_write_rows(dual_q: Path) -> list[dict]:
    out: list[dict] = []
    for row in _load_jsonl(dual_q):
        if row.get("ceo_approved_at") or row.get("status") == "ceo_approved":
            out.append(
                {
                    "id": row.get("id"),
                    "ceo_approved_at": row.get("ceo_approved_at"),
                    "ceo_note": row.get("ceo_note"),
                    "status": row.get("status"),
                }
            )
    return out


def check_write_side_evidence(
    *,
    vc_root: Path | None = None,
    journal: Path | None = None,
    manifest: Path | None = None,
    dual_q: Path | None = None,
) -> dict:
    """写侧：至少 1 次批示/签批端到端证据落盘（禁仅断言文件存在）。"""
    root = Path(vc_root) if vc_root else VC
    journal_path = journal or (root / "data" / ".president-journal.jsonl")
    manifest_path = manifest or (root / "data" / "president-todos-manifest.json")
    dual_path = dual_q or (root / "data" / "dual-ag-discussion-queue.jsonl")

    failures: list[str] = []
    checks: list[dict] = []

    journal_rows = _journal_approve_rows(journal_path)
    manifest_rows = _manifest_write_rows(manifest_path)
    dual_rows = _dual_ag_write_rows(dual_path)

    checks.append({"id": "journal_todo_approve", "ok": len(journal_rows) >= 1, "count": len(journal_rows)})
    checks.append({"id": "manifest_president_fields", "ok": len(manifest_rows) >= 1, "count": len(manifest_rows)})
    checks.append({"id": "dual_ag_ceo_approved", "ok": len(dual_rows) >= 1, "count": len(dual_rows)})

    chains: list[dict] = []
    for jr in journal_rows:
        if jr.get("ts") and jr.get("text"):
            chains.append({"kind": "journal_todo_approve", **jr})

    for mr in manifest_rows:
        if mr.get("presidentAt") and mr.get("todoId"):
            chains.append({"kind": "manifest_president_signoff", **mr})

    for dr in dual_rows:
        if dr.get("ceo_approved_at"):
            chains.append({"kind": "dual_ag_signoff", **dr})

    write_ok = len(chains) >= 1
    checks.append({"id": "write_chain", "ok": write_ok, "chains": len(chains)})

    if not write_ok:
        failures.append(
            "no write-side evidence chain (need journal todo_approve with ts+text, "
            "or manifest presidentAt, or dual-ag ceo_approved_at)"
        )

    return {
        "ok": write_ok,
        "failures": failures,
        "checks": checks,
        "chains": chains[:5],
        "chainCount": len(chains),
    }


def run_gate(*, vc_root: Path | None = None) -> dict:
    read = check_read_side_consistency(vc_root=vc_root)
    write = check_write_side_evidence(vc_root=vc_root)
    failures = (read.get("failures") or []) + (write.get("failures") or [])
    return {
        "gate": "president-todo-writepath-gate",
        "ok": not failures,
        "failures": failures,
        "readSide": read,
        "writeSide": write,
        "evidence": {
            "manifest": str((vc_root or VC) / "data" / "president-todos-manifest.json"),
            "journal": str((vc_root or VC) / "data" / ".president-journal.jsonl"),
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="总裁待办写路径 B06 域 gate")
    ap.add_argument("--gate", action="store_true", help="exit 1 on failure")
    ap.add_argument("--json", action="store_true", help="JSON report")
    ap.add_argument("--vc-root", type=Path, default=None, help="override VC root (tests)")
    args = ap.parse_args()

    report = run_gate(vc_root=args.vc_root)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("OK" if report.get("ok") else "FAIL")
        for f in report.get("failures") or []:
            print(" ", f)

    if args.gate:
        return 0 if report.get("ok") else 1
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
