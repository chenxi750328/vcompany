#!/usr/bin/env python3
"""总裁看板 · 待办（主清单 manifest + 总裁令 + 双 AG 会签）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from urllib.parse import quote

from president_console_lib import LOG, _append, _now_iso, list_orders, post_message, update_order

from vcompany_paths import VC, bootstrap_deploy_env, data_root

bootstrap_deploy_env()

MANIFEST = data_root() / "president-todos-manifest.json"
NEURO_MANIFEST = data_root() / "neuromorphic-todos-manifest.json"
DUAL_Q = data_root() / "dual-ag-discussion-queue.jsonl"
DUAL_REG = data_root() / "dual-ag-discussion-registry.jsonl"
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


INTERVIEW_BUNDLE_TODO_ID = "president-interview-reviewers-20260617"
INTERVIEW_BUNDLE_MEMBERS = (
    ("ag-chenfangxian", "陈方弦", "架构同行评审 1 条 FAIL 理由"),
    ("ag-chenfangduan", "陈方端", "OR 可验证需求 1 条"),
    ("ag-claude-agent", "陈正孤", "集成评审边界 1 句 PASS/FAIL"),
)


def _interview_bundle_progress() -> dict:
    roster = _load_json(VC / "data" / "m0-roster-checklist.json")
    by_id = {m.get("memberId"): m for m in roster.get("members") or [] if m.get("memberId")}
    rows: list[dict] = []
    done = 0
    for mid, name, probe in INTERVIEW_BUNDLE_MEMBERS:
        row = by_id.get(mid) or {}
        ok = row.get("m0Ok") is True
        if ok:
            done += 1
        rows.append(
            {
                "memberId": mid,
                "displayName": name,
                "m0Ok": ok,
                "m0Probe": probe,
                "note": row.get("note") or "",
            }
        )
    return {"members": rows, "done": done, "total": len(INTERVIEW_BUNDLE_MEMBERS), "woRef": "WO-INTERVIEW-03"}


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
    enriched = {
        **item,
        "kind": item.get("kind") or ("primary" if item.get("tier") == "primary" else "manifest"),
        "docLinks": links,
        "actions": item.get("actions") or ["reply"],
    }
    gate = evaluate_todo_gate(enriched)
    enriched.update(gate)
    if enriched.get("todoId") == INTERVIEW_BUNDLE_TODO_ID:
        enriched["interviewBundle"] = True
        enriched["interviewProgress"] = _interview_bundle_progress()
    return enriched


def evaluate_todo_gate(item: dict) -> dict:
    """待办红/绿：前置条件是否满足（≠工单停滞）。"""
    tid = item.get("todoId") or ""
    st = (item.get("status") or "").lower()
    blockers: list[str] = []

    if tid == INTERVIEW_BUNDLE_TODO_ID:
        from ag_readiness_lib import check_openclaw_member_ready  # noqa: WPS433

        prog = _interview_bundle_progress()
        done, total = prog["done"], prog["total"]
        for mid, name, _probe in INTERVIEW_BUNDLE_MEMBERS:
            r = check_openclaw_member_ready(mid)
            if not r.get("ok"):
                blockers.append(f"{name} 通道：{r.get('reason') or '未就绪'}")
        if done >= total:
            label = f"三口试已完成 ({done}/{total})"
        elif done:
            label = f"口试进行中 ({done}/{total})"
        else:
            label = "可开总裁台三口试（一条待办）" if not blockers else "通道未齐"
    elif tid == "tr1-submit-approval-20260611":
        m0 = _load_json(VC / "data" / "m0-roster-checklist.json")
        ok_n = (m0.get("summary") or {}).get("m0Ok") or 0
        if st in ("pending_capability_baseline", "blocked", "suspended"):
            if ok_n < 6:
                blockers.append(f"M0 仅 {ok_n}/25，评审方口试未完成")
            label = "能力基线未齐" if blockers else "可审 TR1 包"
        else:
            label = "可处理"
    elif tid == "quad-sync-arch-syseng-20260615":
        label = "可约四方会"
    elif tid == "dashboard-quick-links-20260611":
        label = "随时可开"
    elif item.get("kind") == "order":
        ost = item.get("status") or ""
        if ost in ("pending", "queued"):
            blockers.append("总裁令尚未派发或待执行")
            label = "待推进"
        else:
            label = "已派发"
    elif st in ("suspended", "blocked", "pending_capability_baseline"):
        blockers.append(item.get("note") or "状态挂起")
        label = "暂不可做"
    else:
        label = "可做"

    gate_ok = not blockers
    return {
        "gateOk": gate_ok,
        "gateLabel": label,
        "gateColor": "green" if gate_ok else "red",
        "gateBlockers": blockers,
    }


def build_president_progress_brief() -> dict:
    """总裁一眼：到底有没有进展（≠工单表指纹）。"""
    if str(VC / "scripts") not in __import__("sys").path:
        __import__("sys").path.insert(0, str(VC / "scripts"))
    from operational_health_lib import (  # noqa: WPS433
        _collect_recent_team_activity,
        check_vp_brain_health,
    )

    activity = _collect_recent_team_activity(within_hours=24.0)
    h = check_vp_brain_health()
    d = h.get("detail") or {}
    signals = activity.get("signals") or []
    wo_h = float(d.get("woProgressStaleHours") or 0)
    m0 = d.get("m0Progress") or "—"
    m0_target = d.get("m0Target") or "25/25 AG"
    m0_note = d.get("m0ProgressNote") or ""
    go = d.get("goQueueNext") or "—"
    has_team_output = bool(activity.get("recent"))

    if has_team_output:
        headline = "有进展"
        verdict = f"近24h 有活动（{', '.join(signals[:3])}）"
    elif d.get("goQueueOwner") == "human-president":
        headline = "等您一步"
        verdict = f"团队并行轨安静；GO {go} 等总裁口试"
    else:
        headline = "需关注"
        verdict = "近24h 未见机读产出"

    return {
        "headline": headline,
        "verdict": verdict,
        "hasTeamOutput": has_team_output,
        "cerebellumRunning": d.get("cerebellumRunning"),
        "m0Progress": m0,
        "m0Target": m0_target,
        "m0ProgressNote": m0_note,
        "woProgressStaleHours": round(wo_h, 1),
        "goQueueNext": go,
        "lines": [
            verdict,
            f"M0 {m0}（目标 {m0_target}）" + (f" · {m0_note}" if m0_note else ""),
            f"VP 小脑：{'在线' if d.get('cerebellumRunning') else '离线'}",
        ],
    }


def _is_done_status(status: str) -> bool:
    return (status or "") in (
        "已完成",
        "done",
        "closed",
        "cancelled",
        "ceo_approved",
        "总裁已阅",
        "总裁附条件",
    )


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
        # 仅 presidentApprove 的项进总裁台；其余陈正共自驱只在类脑看板/每日计划跟踪
        if not item.get("presidentApprove"):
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
                "kind": "neuro_president" if item.get("presidentApprove") else "neuro_agent",
                "section": "类脑 · 待总裁批示" if item.get("presidentApprove") else "类脑 · 陈正共自驱",
                "docLinks": links,
                "actions": item.get("actions")
                or (["approve", "reply"] if item.get("presidentApprove") else ["open_docs"]),
            }
        )
        out[-1].update(evaluate_todo_gate(out[-1]))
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
        secondary[-1].update(evaluate_todo_gate(secondary[-1]))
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
            orders[-1].update(evaluate_todo_gate(orders[-1]))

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
        "progressBrief": build_president_progress_brief(),
        "manifestUpdated": (_load_json(MANIFEST).get("updated") if MANIFEST.is_file() else None),
        "neuroManifestUpdated": (_load_json(NEURO_MANIFEST).get("updated") if NEURO_MANIFEST.is_file() else None),
    }


def _update_manifest_todo(todo_id: str, *, new_status: str, note: str) -> bool:
    """更新 president-todos-manifest 中匹配的 todoId。"""
    if not MANIFEST.is_file():
        return False
    data = _load_json(MANIFEST)
    if not isinstance(data, dict):
        return False
    changed = False
    for section in ("primary", "secondary"):
        for item in data.get(section) or []:
            if item.get("todoId") != todo_id:
                continue
            item["status"] = new_status
            item["presidentNote"] = note
            item["presidentAt"] = _now_iso()
            changed = True
    if changed:
        data["updated"] = _now_iso()
        MANIFEST.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return changed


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

    if todo_id == "neuro-ipd-qa-president-approve-20260608" or todo_id.startswith("neuro-ipd-qa-president-"):
        from neuro_president_approve_lib import apply_president_decision

        act = action if action in ("approve", "conditional", "reject") else "approve"
        if action in ("approve", "approve_done") and not note:
            act = "approve"
        elif action == "conditional":
            act = "conditional"
        elif action == "reject":
            act = "reject"
        return apply_president_decision(action=act, note=note)

    if todo_id == INTERVIEW_BUNDLE_TODO_ID:
        prog = _interview_bundle_progress()
        note = note or "评审方三口试场次结束"
        if action in ("approve", "approve_done"):
            if prog["done"] < prog["total"]:
                note = f"{note}（m0Ok {prog['done']}/{prog['total']}，余者由 VP 补登记）"
        bundle_result: dict | None = None
        if action in ("approve", "approve_done") and prog["done"] >= prog["total"]:
            from interview_bundle_complete import complete_interview_bundle  # noqa: WPS433

            bundle_result = complete_interview_bundle(note=note, by="human-president")
            if not bundle_result.get("ok"):
                raise ValueError(bundle_result.get("error") or "interview_bundle_complete failed")
        if _update_manifest_todo(
            todo_id,
            new_status="done" if bundle_result and bundle_result.get("ok") else (
                "总裁已阅" if action in ("approve", "approve_done") else "总裁附条件"
            ),
            note=note,
        ):
            post_message(
                f"【总裁批·WO-INTERVIEW-03·三口试】{note} · 进度 {prog['done']}/{prog['total']}"
                + (" · 已触发闭环" if bundle_result and bundle_result.get("ok") else ""),
                role="president",
                kind="todo_approve",
            )
            out = {
                "ok": True,
                "todoId": todo_id,
                "status": "done" if bundle_result and bundle_result.get("ok") else "ceo_acknowledged",
                "note": note,
                "interviewProgress": prog,
            }
            if bundle_result:
                out["bundleComplete"] = bundle_result
            return out

    # manifest 主/次待办（含 dual-ag-* 会签稿）
    if _update_manifest_todo(
        todo_id,
        new_status="总裁已阅" if action in ("approve", "approve_done") else "总裁附条件",
        note=note or "总裁看板批准",
    ):
        post_message(
            f"【总裁批·{todo_id}】{note or '已阅批准'}",
            role="president",
            kind="todo_approve",
        )
        return {"ok": True, "todoId": todo_id, "status": "ceo_acknowledged", "note": note}

    if todo_id.startswith("ceo-github-"):
        post_message(f"【总裁批·{todo_id}】{note or '已阅'}", role="president", kind="todo_approve")
        return {"ok": True, "todoId": todo_id, "status": "acknowledged"}

    raise ValueError(f"unknown todo: {todo_id}")


def president_mark_m0_ok(member_id: str, *, note: str = "") -> dict:
    """总裁 M0.0 判过：登记 m0-roster-checklist（三口试 bundle 成员）。"""
    import subprocess

    allowed = {mid for mid, _name, _probe in INTERVIEW_BUNDLE_MEMBERS}
    mid = (member_id or "").strip()
    if mid not in allowed:
        raise ValueError(f"仅三口试成员可在此判过: {', '.join(sorted(allowed))}")

    roster = _load_json(VC / "data" / "m0-roster-checklist.json")
    by_id = {m.get("memberId"): m for m in roster.get("members") or [] if m.get("memberId")}
    row = by_id.get(mid) or {}
    if row.get("m0Ok") is True:
        name = next((n for m, n, _p in INTERVIEW_BUNDLE_MEMBERS if m == mid), mid)
        return {
            "ok": True,
            "memberId": mid,
            "displayName": name,
            "alreadyOk": True,
            "interviewProgress": _interview_bundle_progress(),
        }

    note = (note or "M0.0总裁判").strip()
    script = VC / "scripts" / "m0-roster-mark-ok.py"
    proc = subprocess.run(
        [sys.executable, str(script), mid, "--note", note],
        cwd=str(VC),
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip() or f"exit {proc.returncode}"
        raise ValueError(err)

    name = next((n for m, n, _p in INTERVIEW_BUNDLE_MEMBERS if m == mid), mid)
    prog = _interview_bundle_progress()
    post_message(
        f"【总裁 M0.0 判过·{name}】{note} · 三口试 {prog['done']}/{prog['total']}",
        role="president",
        kind="m0_mark_ok",
    )
    try:
        payload = json.loads((proc.stdout or "").strip() or "{}")
    except json.JSONDecodeError:
        payload = {"ok": True, "memberId": mid}
    return {
        "ok": True,
        "memberId": mid,
        "displayName": name,
        "m0Ok": payload.get("m0Ok"),
        "interviewProgress": prog,
    }


def reply_todo(todo_id: str, text: str) -> dict:
    text = (text or "").strip() or "已阅"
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
