#!/usr/bin/env python3
"""总裁看板 · 待办（主清单 manifest + 总裁令 + 双 AG 会签）。"""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote

from president_console_lib import LOG, _append, _now_iso, list_orders, post_message, update_order

VC = Path("/home/cx/vcompany")
MANIFEST = VC / "data" / "president-todos-manifest.json"
NEURO_MANIFEST = VC / "data" / "neuromorphic-todos-manifest.json"
DUAL_Q = VC / "data" / "dual-ag-discussion-queue.jsonl"
DUAL_REG = VC / "data" / "dual-ag-discussion-registry.jsonl"
DOC_BASE = "/dashboard/"


def _load_json(path: Path) -> dict | list:
    if not path.is_file():
        return {} if path.name.endswith(".json") else []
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


def _save_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + ("\n" if rows else ""),
        encoding="utf-8",
    )


def _reg_by_id() -> dict[str, dict]:
    return {r["id"]: r for r in _load_jsonl(DUAL_REG) if r.get("id")}


def _doc_url(rel: str) -> str:
    """站内文档 → md-viewer；dashboard HTML → 直链；外链原样。"""
    rel = (rel or "").strip()
    if not rel:
        return DOC_BASE
    if rel.startswith(("http://", "https://")):
        return rel
    path = rel if rel.startswith("/") else f"/{rel.lstrip('/')}"
    if path.startswith("/dashboard/") and path.endswith(".html"):
        return path
    if path.endswith(".md"):
        return f"/dashboard/md-viewer.html?src={quote(path, safe='/')}&from=console"
    return path


def _enrich_manifest_item(item: dict) -> dict:
    links = []
    for dl in item.get("docLinks") or []:
        p = dl.get("path", "")
        links.append(
            {
                "label": dl.get("label") or p,
                "path": p,
                "url": _doc_url(p),
            }
        )
    return {
        **item,
        "kind": item.get("kind") or ("primary" if item.get("tier") == "primary" else "manifest"),
        "docLinks": links,
        "actions": item.get("actions") or ["reply"],
    }


def _is_done_status(status: str) -> bool:
    return (status or "") in ("已完成", "done", "closed", "cancelled", "ceo_approved")


def _load_manifest_todos() -> list[dict]:
    raw = _load_json(MANIFEST)
    if not isinstance(raw, dict):
        return []
    out: list[dict] = []
    for item in raw.get("primary") or []:
        if item.get("todoId") and not _is_done_status(item.get("status", "")):
            out.append(_enrich_manifest_item({**item, "section": "今日主待办"}))
    for item in raw.get("secondary") or []:
        if item.get("todoId") and not _is_done_status(item.get("status", "")):
            out.append(_enrich_manifest_item({**item, "section": "会签 / 次要"}))
    return out


def _load_neuro_todos() -> list[dict]:
    raw = _load_json(NEURO_MANIFEST)
    if not isinstance(raw, dict):
        return []
    out: list[dict] = []
    for item in raw.get("agent_driven") or []:
        if not item.get("todoId") or _is_done_status(item.get("status", "")):
            continue
        links = []
        for dl in item.get("docLinks") or []:
            p = dl.get("path", "")
            links.append(
                {
                    "label": dl.get("label") or p,
                    "path": p,
                    "url": dl.get("url") or _doc_url(p),
                }
            )
        out.append(
            {
                **item,
                "tier": "secondary",
                "kind": "neuro_agent",
                "section": "类脑 · 陈正共自驱",
                "docLinks": links,
                "actions": item.get("actions") or ["open_docs"],
            }
        )
    return out


def _dual_ag_stale(rid: str, reg: dict[str, dict]) -> bool:
    reg_row = reg.get(rid) or {}
    if reg_row.get("status") == "closed":
        return True
    return False


def list_todos(*, include_done: bool = False) -> dict:
    """返回 { primary, secondary, orders } 分组，避免混成一团。"""
    primary: list[dict] = []
    secondary: list[dict] = []
    orders: list[dict] = []
    seen_ids: set[str] = set()

    for t in _load_manifest_todos():
        tid = t.get("todoId", "")
        seen_ids.add(tid)
        if t.get("tier") == "primary" or t.get("section") == "今日主待办":
            primary.append(t)
        else:
            secondary.append(t)

    queue_path = VC / "data" / "agent-executor-president-queue.json"
    if queue_path.is_file():
        q = _load_json(queue_path)
        for item in q.get("items") or []:
            if item.get("status") != "open":
                continue
            key = item.get("id") or ""
            todo_id = f"executor:{key}"
            if todo_id in seen_ids:
                continue
            seen_ids.add(todo_id)
            primary.append(
                _enrich_manifest_item(
                    {
                        "todoId": todo_id,
                        "tier": "primary",
                        "kind": "executor_queue",
                        "section": "今日主待办",
                        "title": item.get("reason") or key,
                        "department": "M0 工单执行",
                        "project": item.get("woId") or "—",
                        "status": "待总裁",
                        "priority": "P0",
                        "assigneeVPs": ["陈小五-VP"],
                        "docLinks": [{"label": "总裁台", "path": item.get("dashboard") or "/dashboard/president-console.html"}],
                        "updated": item.get("updatedAt"),
                    }
                )
            )

    for t in _load_neuro_todos():
        tid = t.get("todoId", "")
        if tid in seen_ids:
            continue
        seen_ids.add(tid)
        secondary.append(t)

    reg = _reg_by_id()

    for row in _load_jsonl(DUAL_Q):
        st = row.get("status") or ""
        rid = row.get("id", "")
        if not rid or rid in seen_ids:
            continue
        if st in ("closed", "ceo_approved") and not include_done:
            continue
        if "pending" not in st and st not in ("open", "pending_ceo_signoff"):
            continue
        if _dual_ag_stale(rid, reg):
            continue
        topic = (reg.get(rid) or {}).get("topic") or rid
        signoff = row.get("signoff_path", "")
        secondary.append(
            {
                "todoId": f"dual_ag:{rid}",
                "kind": "dual_ag",
                "tier": "secondary",
                "section": "会签 / 次要",
                "dualAgId": rid,
                "title": topic[:80],
                "department": (reg.get(rid) or {}).get("category", "双AG"),
                "project": rid,
                "status": st,
                "priority": row.get("priority", "P1"),
                "dueAt": "",
                "assigneeVPs": ["陈小五-VP"],
                "delegateVPs": ["陈小二 · PO会签"],
                "poAgent": row.get("po_agent", "main"),
                "docLinks": [{"label": "会签稿", "path": signoff, "url": _doc_url(signoff)}] if signoff else [],
                "signoffPath": signoff,
                "updated": row.get("updated") or row.get("created"),
                "actions": ["reply", "approve", "assign_po"],
            }
        )
        seen_ids.add(rid)

    for o in list_orders():
        st = o.get("status") or "pending"
        if st in ("done", "cancelled") and not include_done:
            continue
        if st in ("pending", "queued", "in_progress", "dispatched"):
            orders.append(
                {
                    "todoId": f"order:{o['orderId']}",
                    "kind": "order",
                    "tier": "order",
                    "section": "总裁令进展",
                    "orderId": o["orderId"],
                    "title": o.get("title") or o["orderId"],
                    "department": "总裁令",
                    "project": o.get("targetMemberId") or "—",
                    "status": st,
                    "priority": "P0" if st == "pending" else "P1",
                    "dueAt": "",
                    "assigneeVPs": ["陈小五-VP"],
                    "delegateVPs": [],
                    "note": o.get("note", ""),
                    "docLinks": [],
                    "updated": o.get("updated") or o.get("created"),
                    "actions": ["reply", "approve_done", "reject"],
                }
            )

    for ev in _load_jsonl(LOG):
        if ev.get("type") != "todo":
            continue
        if ev.get("status") == "done" and not include_done:
            continue
        tid = ev.get("todoId")
        if not tid or tid in seen_ids:
            continue
        secondary.append(
            {
                "todoId": tid,
                "kind": "custom",
                "tier": "secondary",
                "section": "其他",
                "title": ev.get("title", tid),
                "department": ev.get("department", "—"),
                "project": ev.get("project", "—"),
                "status": ev.get("status", "open"),
                "priority": ev.get("priority", "P2"),
                "body": ev.get("body", ""),
                "docLinks": [],
                "updated": ev.get("ts"),
                "actions": ["reply", "approve"],
            }
        )

    flat = primary + secondary + orders
    return {
        "todos": flat,
        "groups": {
            "primary": primary,
            "secondary": secondary,
            "orders": orders,
        },
        "manifestUpdated": (_load_json(MANIFEST).get("updated") if MANIFEST.is_file() else None),
        "neuroManifestUpdated": (_load_json(NEURO_MANIFEST).get("updated") if NEURO_MANIFEST.is_file() else None),
    }


def approve_todo(todo_id: str, *, note: str = "", action: str = "approve") -> dict:
    if todo_id.startswith("order:"):
        oid = todo_id.split(":", 1)[1]
        st = "done" if action in ("approve", "approve_done") else "cancelled"
        update_order(oid, st, note or "总裁看板批复")
        return {"ok": True, "todoId": todo_id, "status": st}

    if todo_id.startswith("dual_ag:"):
        did = todo_id.split(":", 1)[1]
        rows = _load_jsonl(DUAL_Q)
        found = False
        for r in rows:
            if r.get("id") != did:
                continue
            found = True
            r["status"] = "ceo_approved"
            r["ceo_note"] = note
            r["ceo_approved_at"] = _now_iso()
        if not found:
            raise ValueError(f"unknown dual_ag: {did}")
        _save_jsonl(DUAL_Q, rows)
        post_message(f"【总裁批·双AG·{did}】{note or '已阅批准'}", role="president", kind="todo_approve")
        return {"ok": True, "todoId": todo_id, "status": "ceo_approved"}

    if todo_id.startswith("todo-"):
        _append({"type": "todo", "todoId": todo_id, "status": "done", "note": note})
        return {"ok": True, "todoId": todo_id, "status": "done"}

    # manifest 主待办（TR1）— 记录批示，不自动改 IPD 状态
    if todo_id.startswith("tr1-"):
        post_message(
            f"【总裁批·{todo_id}】{note or '已阅'}",
            role="president",
            kind="todo_approve",
        )
        return {"ok": True, "todoId": todo_id, "status": "acknowledged"}

    raise ValueError(f"unknown todo: {todo_id}")


def reply_todo(todo_id: str, text: str) -> dict:
    text = text.strip()
    if not text:
        raise ValueError("empty reply")
    if todo_id.startswith("order:"):
        oid = todo_id.split(":", 1)[1]
        post_message(f"【总裁·{oid}】{text}", role="president", kind="order_reply")
        post_message(f"【VP·{oid}】【总裁批示】{text}", role="vp", kind="reply")
        update_order(oid, "in_progress", text[:300])
        return {"ok": True, "todoId": todo_id}

    if todo_id.startswith("dual_ag:"):
        did = todo_id.split(":", 1)[1]
        post_message(f"【总裁·双AG·{did}】{text}", role="president", kind="dual_ag_reply")
        return {"ok": True, "todoId": todo_id}

    post_message(f"【总裁·待办·{todo_id}】{text}", role="president", kind="todo_reply")
    return {"ok": True, "todoId": todo_id}
