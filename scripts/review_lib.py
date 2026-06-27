#!/usr/bin/env python3
"""集成评审 — 文档/代码/契约统一意见、闭环、质量评估（含缺陷分析/质量目标/评分/基线）。

真源：data/reviews/REV-*.json
消费：人 + AG（outbox 同步为 AG 意见）；契约 reviewNotes 双向镜像。
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

VC = Path("/home/cx/vcompany")
REVIEWS_DIR = VC / "data" / "reviews"
TEAM_MEMBERS = VC / "data" / "team-members.json"
CONTRACTS_DIR = VC / "data" / "contracts" / "active"
ISSUES_DIR = VC / "data" / "issues"
QUALITY_POLICY = VC / "data" / "quality-assessment-policy.json"

_SCRIPTS = VC / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

_SEV_ORDER = {"BLOCK": 0, "WARN": 1, "NOTE": 2, "INFO": 3}
_COMMENT_OPEN = frozenset({"open", "reopened"})
_COMMENT_CLOSED = frozenset({"fixed", "wontfix", "deferred", "accepted"})


def _now() -> str:
    return datetime.now().astimezone().isoformat()


def _load_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def _save_json_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _comment_id() -> str:
    return "C-" + datetime.now().strftime("%Y%m%d%H%M%S%f")[:17]


# 历史评审 ID 合并后的别名（浏览器/书签可能仍带旧 id）
_REVIEW_ID_ALIASES: dict[str, str] = {
    "REV-document-_": "REV-document-交付件_需求分析说明书",
}


def _canonical_review_id(review_id: str) -> str:
    return _REVIEW_ID_ALIASES.get(review_id, review_id)


def _review_id_for(target_type: str, target_id: str) -> str:
    # 保留中文等项目名（\w + UNICODE），避免「需求/架构」两份 TR1 交付件撞 ID
    slug = re.sub(r"[^\w.-]+", "-", target_id, flags=re.UNICODE).strip("-")[:48]
    if not slug or slug == "_":
        slug = re.sub(r"[^\w.-]+", "-", target_id or "doc", flags=re.UNICODE).strip("-")[:48] or "doc"
    return f"REV-{target_type}-{slug}"


def _member_label(member_id: str) -> str:
    data = _load_json(TEAM_MEMBERS) or {}
    for m in data.get("members") or []:
        if m.get("memberId") == member_id:
            return m.get("displayName") or member_id
    return member_id


# 问题单 history / 调度脚本署名 → 编制映射（非 AG 人员）
_SYSTEM_ACTORS: dict[str, tuple[str, str, str]] = {
    "pm-openclaw-wake": ("ag-main", "system", "陈小二·调度投递脚本"),
    "issue_flow": ("ag-main", "system", "issue_flow·编排"),
    "scheduler_lib": ("ag-main", "system", "scheduler_lib·编排"),
    "vp-陈小五": ("human-vp", "human", "陈小五-VP"),
    "陈小五-VP": ("human-vp", "human", "陈小五-VP"),
    "陈小五": ("human-vp", "human", "陈小五-VP"),
}


_SYSTEM_MEMBER_IDS = frozenset(_SYSTEM_ACTORS.keys()) | frozenset({"system", "dashboard"})


def _normalize_comment_actor(c: dict) -> None:
    mid, kind, label = _resolve_actor(c.get("author") or "")
    if kind == "system" or (c.get("author") or "") in _SYSTEM_MEMBER_IDS:
        c["author"] = mid
        c["authorKind"] = "system"
        c["authorLabel"] = label


def _resolve_actor(raw: str) -> tuple[str, str, str]:
    """原始署名 → (memberId, authorKind, displayLabel)。authorKind: human|ag|system。"""
    key = (raw or "").strip()
    if key in _SYSTEM_ACTORS:
        return _SYSTEM_ACTORS[key]
    if key.startswith("human-"):
        return key, "human", _member_label(key)
    if key.startswith("ag-"):
        return key, "ag", _member_label(key)
    if key in ("system", "dashboard", ""):
        return "system", "system", "系统"
    return key, "system", key


def list_review_files() -> list[Path]:
    if not REVIEWS_DIR.is_dir():
        return []
    return sorted(REVIEWS_DIR.glob("REV-*.json"))


def load_review(review_id: str) -> dict:
    cid = _canonical_review_id(review_id)
    p = REVIEWS_DIR / f"{cid}.json"
    if not p.is_file():
        raise ValueError(f"unknown review: {review_id}")
    data = _load_json(p) or {}
    if data:
        data = dict(data)
        _ensure_round_workflow(data)
        if review_id != cid:
            data["aliasOf"] = cid
            data["legacyReviewId"] = review_id
    return data


def save_review(review: dict) -> dict:
    rid = review.get("reviewId")
    if not rid:
        raise ValueError("reviewId required")
    _ensure_round_workflow(review)
    review["updatedAt"] = _now()
    _recompute_summary(review)
    _save_json_atomic(REVIEWS_DIR / f"{rid}.json", review)
    return review


# 交付件模版 · 无独立工单时按 IPD 分工登记作者（供「本轮提交」派发）
_TEMPLATE_DOC_OWNERS: dict[str, tuple[str, str]] = {
    "docs/templates/交付件_需求分析和系统设计说明书.md": ("ag-chenfangsi", "WO-REQ-TR1-ANALYSIS"),
    "docs/templates/交付件_需求分析和特性设计说明书.md": ("ag-chenfangsi", "WO-DESIGN-HEARTBEAT-V1"),
    "docs/templates/交付件_需求分析说明书.md": ("ag-chenfangsi", "WO-REQ-TR1-ANALYSIS"),
    "docs/templates/交付件_系统设计说明书.md": ("ag-chenfangsi", "WO-REQ-TR1-ANALYSIS"),
    "docs/templates/交付件_架构设计说明书.md": ("ag-chenfangzhu", "WO-DESIGN-TR1-ARCH"),
}


DELIVERABLES_V1 = VC / "data/projects/vcompany-v1/deliverables-v1.json"


def _deliverable_pack_meta() -> dict[str, dict]:
    """path / reviewId → integrationReviewPack item."""
    data = _load_json(DELIVERABLES_V1) or {}
    out: dict[str, dict] = {}
    for item in data.get("integrationReviewPack") or []:
        path = (item.get("path") or "").lstrip("/")
        if path:
            out[path] = item
        rid = item.get("reviewId")
        if rid:
            out[f"review:{rid}"] = item
    return out


def _title_for_document(rel: str) -> str:
    norm = rel.lstrip("/")
    pack = _deliverable_pack_meta()
    item = pack.get(norm)
    if item:
        kind = {"deliverable": "交付件", "checklist": "检查单", "template": "模版"}.get(item.get("kind"), "文档")
        return f"{kind} · {item.get('title') or norm}"
    return f"文档评审 · {rel}"


def _owner_for_deliverable(rel: str) -> tuple[str | None, str | None]:
    """从工单 deliverable / templateRef / 模版表 / deliverables-v1 反查作者 memberId / woId。"""
    norm = rel.lstrip("/")
    pack_item = _deliverable_pack_meta().get(norm)
    if pack_item:
        return pack_item.get("owner"), pack_item.get("woRef")
    if norm in _TEMPLATE_DOC_OWNERS:
        return _TEMPLATE_DOC_OWNERS[norm]
    wo_dir = VC / "data" / "work-orders"
    if not wo_dir.is_dir():
        return None, None
    for fp in wo_dir.glob("WO-*.json"):
        wo = _load_json(fp) or {}
        deliv = (wo.get("links") or {}).get("deliverable") or ""
        tref = (wo.get("templateRef") or "").lstrip("/")
        if deliv.lstrip("/") == norm or tref == norm:
            owner = (wo.get("owner") or {}).get("memberId")
            return owner, wo.get("id")
    return None, None


def create_review(
    *,
    target_type: str,
    target_id: str,
    title: str,
    target_ref: str | None = None,
    project_id: str = "vcompany-v1",
    reviewers: list[dict] | None = None,
    owner_member_id: str | None = None,
    wo_ref: str | None = None,
) -> dict:
    rid = _review_id_for(target_type, target_id)
    existing = REVIEWS_DIR / f"{rid}.json"
    if existing.is_file():
        review = load_review(rid)
        changed = False
        if owner_member_id and review.get("ownerMemberId") != owner_member_id:
            review["ownerMemberId"] = owner_member_id
            changed = True
        if wo_ref and review.get("woRef") != wo_ref:
            review["woRef"] = wo_ref
            changed = True
        new_title = title or (
            _title_for_document(target_ref) if target_type == "document" and target_ref else None
        )
        if new_title and review.get("title") != new_title:
            review["title"] = new_title
            changed = True
        if reviewers:
            merged = {r.get("memberId"): r for r in (review.get("reviewers") or [])}
            for r in reviewers:
                mid = r.get("memberId")
                if not mid:
                    continue
                if mid not in merged:
                    merged[mid] = dict(r)
                    changed = True
                else:
                    cur = merged[mid]
                    for key in ("track", "role", "displayName", "reviewerKind"):
                        if r.get(key) and cur.get(key) != r.get(key):
                            cur[key] = r[key]
                            changed = True
            if changed:
                review["reviewers"] = list(merged.values())
        return save_review(review) if changed else review
    review = {
        "reviewId": rid,
        "targetType": target_type,
        "targetId": target_id,
        "targetRef": target_ref,
        "title": title,
        "projectId": project_id,
        "status": "open",
        "ownerMemberId": owner_member_id,
        "woRef": wo_ref,
        "reviewers": reviewers or [],
        "comments": [],
        "rounds": [],
        "closure": {"verdict": None, "closedAt": None, "closedBy": None},
        "defectSummary": {},
        "qualityGoals": _default_quality_goals(),
        "qualityAssessment": {},
        "createdAt": _now(),
        "updatedAt": _now(),
        "sources": [],
    }
    return save_review(review)


def _find_comment(review: dict, comment_id: str) -> dict | None:
    for c in review.get("comments") or []:
        if c.get("commentId") == comment_id:
            return c
    return None


def _dedupe_key(c: dict) -> str:
    raw = f"{c.get('sourceRef','')}|{c.get('author','')}|{c.get('body','')}|{c.get('ts','')}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def add_comment(
    review_id: str,
    *,
    author: str,
    body: str,
    severity: str = "NOTE",
    category: str = "general",
    author_kind: str = "human",
    location: dict | None = None,
    source: str = "dashboard",
    source_ref: str | None = None,
    status: str = "open",
) -> dict:
    review = _ensure_round_workflow(load_review(review_id))
    _assert_can_add_comment(review)
    body = (body or "").strip()
    if not body:
        raise ValueError("评审意见不能为空")
    for r in review.get("reviewers") or []:
        if r.get("memberId") == author and r.get("reviewerKind") == "process_audit":
            category = "process_audit"
            break
    sev = severity.upper() if severity else "NOTE"
    if sev not in _SEV_ORDER:
        sev = "NOTE"
    entry = {
        "commentId": _comment_id(),
        "ts": _now(),
        "author": author,
        "authorLabel": _member_label(author),
        "authorKind": author_kind,
        "severity": sev,
        "category": category,
        "location": location or {},
        "body": body,
        "status": status,
        "source": source,
        "sourceRef": source_ref,
        "resolvedAt": None,
        "resolvedBy": None,
        "resolution": None,
        "dedupeKey": None,
    }
    entry["dedupeKey"] = _dedupe_key(entry)
    keys = {c.get("dedupeKey") for c in review.get("comments") or []}
    if entry["dedupeKey"] in keys:
        return review
    _stamp_comment_round(entry, review)
    review.setdefault("comments", []).append(entry)
    review["status"] = "in_progress"
    saved = save_review(review)
    if saved.get("targetType") == "contract" and source == "dashboard":
        mirror_comment_to_contract(saved, entry)
    return saved


def resolve_comment(
    review_id: str,
    comment_id: str,
    *,
    status: str,
    resolved_by: str,
    resolution: str = "",
) -> dict:
    if status not in _COMMENT_CLOSED:
        raise ValueError(f"status 须为 {sorted(_COMMENT_CLOSED)}")
    review = load_review(review_id)
    c = _find_comment(review, comment_id)
    if not c:
        raise ValueError(f"unknown comment: {comment_id}")
    c["status"] = status
    c["resolvedAt"] = _now()
    c["resolvedBy"] = resolved_by
    c["resolution"] = (resolution or "").strip()
    _maybe_close_review(review)
    return save_review(review)


def close_review(review_id: str, *, verdict: str, by: str, note: str = "") -> dict:
    if verdict not in ("PASS", "FAIL", "CONDITIONAL"):
        raise ValueError("verdict 须 PASS|FAIL|CONDITIONAL")
    review = load_review(review_id)
    review["status"] = "closed"
    review["closure"] = {
        "verdict": verdict,
        "closedAt": _now(),
        "closedBy": by,
        "note": (note or "").strip(),
    }
    return save_review(review)


def _maybe_close_review(review: dict) -> None:
    open_blocks = [
        c
        for c in review.get("comments") or []
        if c.get("severity") == "BLOCK" and c.get("status") in _COMMENT_OPEN
    ]
    if not open_blocks and review.get("status") != "closed":
        review["status"] = "ready_to_close"


def _recompute_summary(review: dict) -> None:
    comments = review.get("comments") or []
    open_c = [c for c in comments if c.get("status") in _COMMENT_OPEN]
    closed_c = [c for c in comments if c.get("status") in _COMMENT_CLOSED]
    by_sev: dict[str, int] = {"BLOCK": 0, "WARN": 0, "NOTE": 0, "INFO": 0}
    by_cat: dict[str, int] = {}
    for c in open_c:
        sev = c.get("severity", "NOTE")
        by_sev[sev] = by_sev.get(sev, 0) + 1
        cat = c.get("category", "general")
        by_cat[cat] = by_cat.get(cat, 0) + 1
    defect_open = [c for c in open_c if c.get("severity") in ("BLOCK", "WARN") or c.get("category") == "defect"]
    total = len(comments)
    review["defectSummary"] = {
        "totalComments": total,
        "open": len(open_c),
        "closed": len(closed_c),
        "openBySeverity": by_sev,
        "openByCategory": by_cat,
        "openDefects": len(defect_open),
        "closureRate": round(len(closed_c) / total, 3) if total else 1.0,
        "blockersOpen": by_sev.get("BLOCK", 0),
    }
    review["qualityAssessment"] = _compute_quality_assessment(review)


def load_quality_policy() -> dict:
    return _load_json(QUALITY_POLICY) or {}


def _default_quality_goals() -> dict:
    g = (load_quality_policy().get("goals") or {})
    return {
        "overallScore": g.get("overallScore", 70),
        "defectScore": g.get("defectScore", 75),
        "closureScore": g.get("closureScore", 85),
        "gateScore": g.get("gateScore", 100),
        "signoffScore": g.get("signoffScore", 100),
        "blockersOpen": g.get("blockersOpen", 0),
        "openWarnMax": g.get("openWarnMax", 3),
    }


def _score_defect(summary: dict) -> float:
    s = 100.0
    s -= summary.get("blockersOpen", 0) * 25
    s -= (summary.get("openBySeverity") or {}).get("WARN", 0) * 8
    s -= summary.get("openDefects", 0) * 5
    return round(max(0.0, min(100.0, s)), 1)


def _score_closure(summary: dict) -> float:
    return round((summary.get("closureRate") or 0) * 100, 1)


def _score_gate_for_review(review: dict) -> float:
    if review.get("targetType") != "contract":
        return 100.0
    try:
        from contract_lib import run_gate  # noqa: E402

        gate = run_gate(review["targetId"])
        return 100.0 if gate.get("ok") else 35.0
    except Exception:
        return 0.0


def _score_signoff_for_review(review: dict) -> float:
    if review.get("targetType") != "contract":
        closure = review.get("closure") or {}
        if closure.get("verdict") == "PASS":
            return 100.0
        if closure.get("verdict") in ("CONDITIONAL",):
            return 75.0
        return 80.0 if review.get("status") == "ready_to_close" else 60.0
    rev = review.get("contractReviews") or {}
    sr = (rev.get("sr") or {}).get("status") == "approved"
    ar = (rev.get("ar") or {}).get("status") == "approved"
    return float((50 if sr else 0) + (50 if ar else 0))


def _weights_for(review: dict, policy: dict) -> dict[str, float]:
    tt = review.get("targetType", "document")
    by_type = (policy.get("weightsByTargetType") or {}).get(tt)
    return by_type or policy.get("weights") or {
        "defect": 0.3,
        "closure": 0.2,
        "gate": 0.25,
        "signoff": 0.25,
    }


def _compute_quality_assessment(review: dict) -> dict:
    policy = load_quality_policy()
    goals = review.get("qualityGoals") or _default_quality_goals()
    summary = review.get("defectSummary") or {}
    scores = {
        "defect": _score_defect(summary),
        "closure": _score_closure(summary),
        "gate": _score_gate_for_review(review),
        "signoff": _score_signoff_for_review(review),
    }
    w = _weights_for(review, policy)
    overall = round(
        sum(scores[k] * w.get(k, 0) for k in scores),
        1,
    )
    baseline_cfg = policy.get("baseline") or {}
    criteria: list[dict] = []
    ok_overall = overall >= goals.get("overallScore", baseline_cfg.get("minOverallScore", 70))
    criteria.append({"id": "overallScore", "label": "综合分", "met": ok_overall, "actual": overall, "target": goals.get("overallScore")})
    ok_block = summary.get("blockersOpen", 0) <= goals.get("blockersOpen", 0)
    criteria.append({"id": "blockers", "label": "BLOCK 开放", "met": ok_block, "actual": summary.get("blockersOpen", 0), "target": goals.get("blockersOpen", 0)})
    ok_defect = scores["defect"] >= goals.get("defectScore", 75)
    criteria.append({"id": "defectScore", "label": "缺陷分", "met": ok_defect, "actual": scores["defect"], "target": goals.get("defectScore")})
    ok_closure = scores["closure"] >= goals.get("closureScore", 85)
    criteria.append({"id": "closureScore", "label": "闭环分", "met": ok_closure, "actual": scores["closure"], "target": goals.get("closureScore")})
    if review.get("targetType") == "contract":
        ok_gate = scores["gate"] >= goals.get("gateScore", 100)
        criteria.append({"id": "gateScore", "label": "闸门分", "met": ok_gate, "actual": scores["gate"], "target": goals.get("gateScore")})
        ok_sign = scores["signoff"] >= goals.get("signoffScore", 100)
        criteria.append({"id": "signoffScore", "label": "签批分", "met": ok_sign, "actual": scores["signoff"], "target": goals.get("signoffScore")})
        phase = review.get("contractPhase") or ""
        need_phase = baseline_cfg.get("contractPhaseForBaseline", "ar_review")
        ok_phase = phase == need_phase
        criteria.append({"id": "contractPhase", "label": "契约阶段", "met": ok_phase, "actual": phase, "target": need_phase})
    baseline_ready = all(c["met"] for c in criteria)
    grade = "A" if overall >= 90 else "B" if overall >= 80 else "C" if overall >= 70 else "D" if overall >= 60 else "F"
    return {
        "scores": scores,
        "weights": w,
        "overallScore": overall,
        "grade": grade,
        "goals": goals,
        "criteria": criteria,
        "baselineReady": baseline_ready,
        "baselineStatus": review.get("baselineDelivery") or {},
        "computedAt": _now(),
    }


def quality_assessment(review_id: str) -> dict:
    review = _ensure_round_workflow(load_review(review_id))
    qa = review.get("qualityAssessment") or _compute_quality_assessment(review)
    defects = _defect_analysis_payload(review)
    return {
        "reviewId": review_id,
        "title": review.get("title"),
        "targetType": review.get("targetType"),
        "targetId": review.get("targetId"),
        "status": review.get("status"),
        "roundWorkflow": review.get("roundWorkflow"),
        "qualityGoals": qa.get("goals") or review.get("qualityGoals"),
        "scores": qa.get("scores"),
        "weights": qa.get("weights"),
        "overallScore": qa.get("overallScore"),
        "grade": qa.get("grade"),
        "criteria": qa.get("criteria"),
        "baselineReady": qa.get("baselineReady"),
        "baselineDelivery": qa.get("baselineStatus"),
        "defects": defects,
        "closure": review.get("closure"),
        "processAudit": process_audit_checklist(review),
    }


def _defect_analysis_payload(review: dict) -> dict:
    comments = review.get("comments") or []
    open_items = sorted(
        [c for c in comments if c.get("status") in _COMMENT_OPEN],
        key=lambda x: (_SEV_ORDER.get(x.get("severity", "NOTE"), 9), x.get("ts", "")),
    )
    hotspots: dict[str, int] = {}
    for c in comments:
        loc = c.get("location") or {}
        key = loc.get("file") or loc.get("layer") or review.get("targetRef") or "general"
        hotspots[key] = hotspots.get(key, 0) + 1
    resolve_hours: list[float] = []
    for c in comments:
        if c.get("resolvedAt") and c.get("ts"):
            try:
                t0 = datetime.fromisoformat(c["ts"])
                t1 = datetime.fromisoformat(c["resolvedAt"])
                resolve_hours.append((t1 - t0).total_seconds() / 3600)
            except ValueError:
                pass
    summary = review.get("defectSummary") or {}
    return {
        "summary": summary,
        "topOpen": [
            {
                "commentId": c.get("commentId"),
                "severity": c.get("severity"),
                "author": c.get("authorLabel"),
                "body": (c.get("body") or "")[:200],
                "location": c.get("location"),
            }
            for c in open_items[:12]
        ],
        "hotspots": sorted(hotspots.items(), key=lambda x: -x[1])[:10],
        "avgResolveHours": round(sum(resolve_hours) / len(resolve_hours), 2) if resolve_hours else None,
    }


def defect_analysis(review_id: str) -> dict:
    """兼容旧 API；内容并入 quality_assessment.defects。"""
    qa = quality_assessment(review_id)
    d = qa.get("defects") or {}
    return {
        "reviewId": review_id,
        "title": qa.get("title"),
        "status": qa.get("status"),
        "summary": d.get("summary") or {},
        "topOpen": d.get("topOpen") or [],
        "hotspots": d.get("hotspots") or [],
        "avgResolveHours": d.get("avgResolveHours"),
        "closure": qa.get("closure"),
        "overallScore": qa.get("overallScore"),
        "baselineReady": qa.get("baselineReady"),
    }


def baseline_deliver(review_id: str, *, by: str, note: str = "") -> dict:
    """质量评估达标 → 关闭评审并触发版本基线化交付（契约 → phase=baseline）。"""
    review = load_review(review_id)
    qa = review.get("qualityAssessment") or _compute_quality_assessment(review)
    if not qa.get("baselineReady"):
        failed = [c for c in qa.get("criteria") or [] if not c.get("met")]
        raise ValueError(
            "质量未达标，不能基线化："
            + "；".join(f"{c.get('label')} 实际={c.get('actual')} 目标={c.get('target')}" for c in failed)
        )
    closed = close_review(review_id, verdict="PASS", by=by, note=note or "质量评估达标·基线化交付")
    contract_result = None
    if closed.get("targetType") == "contract":
        from contract_lib import transition_phase  # noqa: E402

        contract_result = transition_phase(
            closed["targetId"],
            target="baseline",
            by=by,
            note=note or "质量评估达标·看板基线化",
        )
    review = load_review(review_id)
    review["baselineDelivery"] = {
        "baselinedAt": _now(),
        "by": by,
        "note": (note or "").strip(),
        "contractTransition": contract_result is not None,
        "overallScore": qa.get("overallScore"),
        "grade": qa.get("grade"),
    }
    if contract_result:
        review["contractPhase"] = (contract_result.get("workflow") or {}).get("phase")
    saved = save_review(review)
    return {
        "ok": True,
        "review": saved,
        "qualityAssessment": saved.get("qualityAssessment"),
        "contract": contract_result,
    }


def list_reviews(
    *,
    project_id: str | None = None,
    target_type: str | None = None,
    status: str | None = None,
) -> list[dict]:
    rows: list[dict] = []
    for fp in list_review_files():
        r = _load_json(fp)
        if not r:
            continue
        if project_id and r.get("projectId") != project_id:
            continue
        if target_type and r.get("targetType") != target_type:
            continue
        if status and r.get("status") != status:
            continue
        rows.append(_review_summary(r))
    return rows


def _review_summary(r: dict) -> dict:
    wf = r.get("roundWorkflow") or {}
    return {
        "reviewId": r.get("reviewId"),
        "targetType": r.get("targetType"),
        "targetId": r.get("targetId"),
        "targetRef": r.get("targetRef"),
        "title": r.get("title"),
        "status": r.get("status"),
        "roundPhase": wf.get("phase"),
        "roundNumber": wf.get("roundNumber"),
        "docVersion": (wf.get("docBinding") or {}).get("version"),
        "projectId": r.get("projectId"),
        "updatedAt": r.get("updatedAt"),
        "defectSummary": r.get("defectSummary"),
        "qualityAssessment": {
            "overallScore": (r.get("qualityAssessment") or {}).get("overallScore"),
            "grade": (r.get("qualityAssessment") or {}).get("grade"),
            "baselineReady": (r.get("qualityAssessment") or {}).get("baselineReady"),
        },
        "closure": r.get("closure"),
    }


def _resolve_outbox_author(payload: dict) -> tuple[str, str]:
    """outbox JSON → (memberId, displayLabel)。"""
    raw = str(payload.get("reviewer") or payload.get("persona") or payload.get("reviewerName") or "")
    if raw.startswith("ag-") or raw.startswith("human-"):
        return raw, _member_label(raw)
    role = str(payload.get("role") or "").lower()
    if role == "ar":
        return "ag-chenfangsi", "陈方思"
    if role == "sr":
        return "ag-chenfangzhu", "陈方柱"
    for token, mid in (
        ("陈方柱", "ag-chenfangzhu"),
        ("陈方思", "ag-chenfangsi"),
        ("陈方弦", "ag-chenfangxian"),
        ("陈小二", "ag-main"),
        ("陈小七", "ag-chenxiaoqi"),
    ):
        if token in raw:
            return mid, _member_label(mid)
    if payload.get("reviewer"):
        return f"ag-{payload.get('id', 'unknown')}", raw
    return "ag-unknown", raw or "AG"


def _outbox_matches_document(payload: dict, rel: str, wo_ref: str | None) -> bool:
    if wo_ref and payload.get("woId") == wo_ref:
        return True
    blob = json.dumps(payload, ensure_ascii=False)
    if rel in blob:
        return True
    for item in payload.get("deliverables") or []:
        if rel in str(item):
            return True
    return False


def _import_document_outbox(review: dict, rel: str, wo_ref: str | None) -> int:
    """扫描各成员 outbox，把 AG 评审专家意见汇入文档评审。"""
    added = 0
    data_dir = VC / "data"
    if not data_dir.is_dir():
        return 0

    def _ingest(
        *,
        author: str,
        author_label: str,
        body: str,
        severity: str,
        category: str,
        source_ref: str,
        layer: str = "",
        status: str = "open",
        ts: str | None = None,
    ) -> None:
        nonlocal added
        body = (body or "").strip()
        if not body:
            return
        if _append_if_new(
            review,
            author=author,
            author_kind="ag",
            body=body,
            severity=severity,
            category=category,
            source="outbox",
            source_ref=source_ref,
            location={"file": rel, "layer": layer} if layer else {"file": rel},
            status=status,
            ts=ts,
        ):
            added += 1
            c = review["comments"][-1]
            if author_label:
                c["authorLabel"] = author_label

    for member_dir in sorted(data_dir.iterdir()):
        outbox = member_dir / "outbox"
        if not outbox.is_dir():
            continue
        for fp in sorted(outbox.glob("*.json")):
            payload = _load_json(fp) or {}
            if not _outbox_matches_document(payload, rel, wo_ref):
                continue
            cutoff = review.get("outboxSyncAfter")
            if cutoff:
                ts = payload.get("finishedAt") or payload.get("ts") or ""
                if ts and ts < cutoff:
                    continue
            author, author_label = _resolve_outbox_author(payload)
            rel_path = str(fp.relative_to(VC))
            oid = payload.get("id") or fp.stem
            verdict = str(payload.get("verdict") or "").upper()
            layer = str(payload.get("role") or "").upper() or (
                "SR" if "sr" in fp.stem or "arch-design" in fp.stem else "AR" if "ar" in fp.stem else ""
            )
            pass_status = verdict in ("PASS", "APPROVE", "LGTM", "OK") or "PASS" in verdict
            main = (payload.get("output") or payload.get("summary") or "").strip()
            if main:
                _ingest(
                    author=author,
                    author_label=author_label,
                    body=main,
                    severity="INFO" if pass_status else "NOTE",
                    category="architecture" if layer == "SR" else "implementation",
                    source_ref=f"{rel_path}#output",
                    layer=layer,
                    status="fixed" if pass_status and not payload.get("issues") else "open",
                    ts=payload.get("finishedAt") or payload.get("ts"),
                )
            for i, item in enumerate(payload.get("issues") or []):
                if isinstance(item, dict):
                    sev = str(item.get("severity") or "NOTE").upper()
                    body = item.get("content") or item.get("body") or json.dumps(item, ensure_ascii=False)
                else:
                    sev, body = "NOTE", str(item)
                _ingest(
                    author=author,
                    author_label=author_label,
                    body=body,
                    severity=sev if sev in _SEV_ORDER else "NOTE",
                    category="defect" if sev in ("BLOCK", "WARN") else "general",
                    source_ref=f"{rel_path}#issue:{i}",
                    layer=layer,
                    ts=payload.get("finishedAt") or payload.get("ts"),
                )
            for i, item in enumerate(payload.get("responses") or []):
                if not isinstance(item, dict):
                    continue
                sev = str(item.get("severity") or "NOTE").upper()
                ref = item.get("ref") or ""
                resp = item.get("response") or ""
                body = f"{ref}: {resp}".strip(": ")
                _ingest(
                    author=author,
                    author_label=author_label,
                    body=body,
                    severity=sev if sev in _SEV_ORDER else "NOTE",
                    category="general",
                    source_ref=f"{rel_path}#response:{i}",
                    layer=layer,
                    status="fixed",
                    ts=payload.get("ts"),
                )
            for key, blocks in (
                ("blocks_for_landing", "BLOCK"),
                ("blocksForTR2", "BLOCK"),
                ("tr1LegacyItems", "WARN"),
            ):
                for i, blk in enumerate(payload.get(key) or []):
                    _ingest(
                        author=author,
                        author_label=author_label,
                        body=str(blk),
                        severity=blocks,
                        category="defect",
                        source_ref=f"{rel_path}#{key}:{i}",
                        layer=layer,
                        status="open",
                        ts=payload.get("finishedAt") or payload.get("ts"),
                    )
            for i, risk in enumerate(payload.get("risks") or []):
                if isinstance(risk, dict):
                    body = risk.get("desc") or risk.get("content") or json.dumps(risk, ensure_ascii=False)
                    sev = "WARN" if str(risk.get("severity", "")).startswith("P") else "NOTE"
                else:
                    body, sev = str(risk), "WARN"
                _ingest(
                    author=author,
                    author_label=author_label,
                    body=body,
                    severity=sev,
                    category="architecture",
                    source_ref=f"{rel_path}#risk:{i}",
                    layer=layer,
                    ts=payload.get("finishedAt") or payload.get("ts"),
                )
            ar_eval = payload.get("arEvaluation") or {}
            for k, v in (ar_eval.get("criteria") or {}).items():
                _ingest(
                    author=author,
                    author_label=author_label,
                    body=f"{k}: {v}",
                    severity="NOTE",
                    category="implementation",
                    source_ref=f"{rel_path}#arEval:{k}",
                    layer="AR",
                    ts=payload.get("finishedAt") or payload.get("ts"),
                )
            for k, v in (payload.get("addressingPeerReviewWarns") or {}).items():
                _ingest(
                    author=author,
                    author_label=author_label,
                    body=f"{k}: {v}",
                    severity="WARN",
                    category="general",
                    source_ref=f"{rel_path}#peerWarn:{k}",
                    layer="AR",
                    status="fixed",
                    ts=payload.get("finishedAt") or payload.get("ts"),
                )
            note = (payload.get("note") or "").strip()
            if note:
                _ingest(
                    author=author,
                    author_label=author_label,
                    body=note,
                    severity="INFO",
                    category="general",
                    source_ref=f"{rel_path}#note",
                    layer=layer,
                    ts=payload.get("finishedAt") or payload.get("ts"),
                )
    if added and "outbox" not in (review.get("sources") or []):
        review.setdefault("sources", []).append("outbox")
    return added


def _tr1_content_reviewers() -> list[dict]:
    """TR1 内容评审（评文档/方案本身）· DEV + TE + 同行。"""
    return [
        {
            "track": "dev",
            "memberId": "ag-cursor-agent",
            "displayName": "陈正飞",
            "role": "开发·可实现性/地基",
            "reviewerKind": "content",
        },
        {
            "track": "te",
            "memberId": "ag-llama-agent",
            "displayName": "陈正齐",
            "role": "测试·可验证性",
            "reviewerKind": "content",
        },
        {
            "track": "peer",
            "memberId": "ag-claude-agent",
            "displayName": "陈正孤",
            "role": "同行评审·文档/代码",
            "reviewerKind": "content",
        },
    ]


def _tr1_qa_process_auditors() -> list[dict]:
    """TR1 QA（评过程与质量达标，非主审文档正文）。"""
    return [
        {
            "track": "qa-audit",
            "memberId": "ag-chenfangse",
            "displayName": "陈方瑟",
            "role": "QA·过程审计/质量达标",
            "reviewerKind": "process_audit",
        },
    ]


def process_audit_checklist(review: dict) -> dict:
    """QA 过程审计清单 — 评审是否规范、质量是否达标（机读 + 看板状态）。"""
    wf = review.get("roundWorkflow") or {}
    qa = review.get("qualityAssessment") or {}
    ds = review.get("defectSummary") or {}
    required = wf.get("requiredSubmitters") or _required_submitters(review)
    subs = wf.get("submissions") or {}
    content_ids = [
        r.get("memberId")
        for r in review.get("reviewers") or []
        if r.get("reviewerKind") != "process_audit" and r.get("memberId")
    ]
    audit_ids = [
        r.get("memberId")
        for r in review.get("reviewers") or []
        if r.get("reviewerKind") == "process_audit" and r.get("memberId")
    ]
    checks = [
        {
            "id": "roundPhase",
            "label": "轮次阶段已登记",
            "met": bool(wf.get("phase")),
            "actual": wf.get("phase"),
        },
        {
            "id": "docBinding",
            "label": "文档版本已绑定",
            "met": bool((wf.get("docBinding") or {}).get("contentHash")),
            "actual": (wf.get("docBinding") or {}).get("version"),
        },
        {
            "id": "contentGate",
            "label": "内容评审专家已齐",
            "met": all(mid in subs for mid in content_ids if mid in required),
            "actual": f"{sum(1 for m in content_ids if m in subs)}/{len(content_ids)}",
        },
        {
            "id": "blockers",
            "label": "BLOCK 开放 = 0（或已标延期）",
            "met": (ds.get("blockersOpen") or 0) == 0,
            "actual": ds.get("blockersOpen", 0),
        },
        {
            "id": "qualityScore",
            "label": "综合质量分达标",
            "met": bool(qa.get("baselineReady")),
            "actual": qa.get("overallScore"),
            "target": (qa.get("goals") or {}).get("overallScore"),
        },
        {
            "id": "closure",
            "label": "闭环率达标",
            "met": (ds.get("closureRate") or 0) >= 0.85,
            "actual": round((ds.get("closureRate") or 0) * 100),
            "target": 85,
        },
    ]
    audit_subs = {k: v for k, v in subs.items() if k in audit_ids}
    return {
        "reviewId": review.get("reviewId"),
        "phase": wf.get("phase"),
        "roundNumber": wf.get("roundNumber"),
        "processAuditors": audit_ids,
        "auditSubmissions": audit_subs,
        "checks": checks,
        "processAuditReady": all(c["met"] for c in checks[:4]),
        "qualityReady": qa.get("baselineReady", False),
    }


def _default_reviewers_for_wo(wo_ref: str | None) -> list[dict]:
    cross = _tr1_content_reviewers()
    auditors = _tr1_qa_process_auditors()
    if wo_ref == "WO-DESIGN-TR1-ARCH":
        return [
            {
                "track": "sr",
                "memberId": "ag-chenfangzhu",
                "displayName": "陈方柱",
                "role": "架构师·SR",
                "reviewerKind": "content",
            },
            {
                "track": "ar",
                "memberId": "ag-chenfangsi",
                "displayName": "陈方思",
                "role": "系统工程师·AR",
                "reviewerKind": "content",
            },
            *cross,
            *auditors,
        ]
    if wo_ref == "WO-REQ-TR1-ANALYSIS":
        return [
            {
                "track": "se",
                "memberId": "ag-chenfangsi",
                "displayName": "陈方思",
                "role": "系统工程师",
                "reviewerKind": "content",
            },
            *cross,
            *auditors,
        ]
    return []


def delete_comment(review_id: str, comment_id: str, *, by: str) -> dict:
    review = load_review(review_id)
    c = _find_comment(review, comment_id)
    if not c:
        raise ValueError(f"unknown comment: {comment_id}")
    if c.get("authorKind") == "ag" and c.get("source") == "outbox":
        raise ValueError("AG outbox 意见不可删除（请改 outbox 或标 fixed）")
    if c.get("source") not in ("dashboard", "document_marker") and not str(by).startswith("human-"):
        raise ValueError("仅人审批注可删除")
    review["comments"] = [x for x in review.get("comments") or [] if x.get("commentId") != comment_id]
    return save_review(review)


def update_comment(
    review_id: str,
    comment_id: str,
    *,
    by: str,
    body: str | None = None,
    severity: str | None = None,
) -> dict:
    review = load_review(review_id)
    c = _find_comment(review, comment_id)
    if not c:
        raise ValueError(f"unknown comment: {comment_id}")
    if c.get("authorKind") == "ag" and c.get("source") == "outbox":
        raise ValueError("AG outbox 意见不可改（请更新 outbox 后同步）")
    if body is not None:
        c["body"] = body.strip()
    if severity is not None:
        sev = severity.upper()
        if sev in _SEV_ORDER:
            c["severity"] = sev
    c["dedupeKey"] = _dedupe_key(c)
    c["editedAt"] = _now()
    c["editedBy"] = by
    return save_review(review)


def compute_ag_contribution_stats() -> dict:
    """汇总 AG 评审贡献 — 任职/绩效参考数据。"""
    by_member: dict[str, dict] = {}
    by_type: dict[str, int] = {"document": 0, "contract": 0, "code": 0, "issue": 0}
    for fp in list_review_files():
        r = _load_json(fp) or {}
        tt = r.get("targetType") or "other"
        by_type[tt] = by_type.get(tt, 0) + 1
        for c in r.get("comments") or []:
            kind = c.get("authorKind") or c.get("author_kind")
            mid = c.get("author") or ""
            if kind == "system" or mid in _SYSTEM_MEMBER_IDS:
                continue
            if kind != "ag" and not str(mid).startswith("ag-"):
                continue
            mid = c.get("author") or "ag-unknown"
            row = by_member.setdefault(
                mid,
                {
                    "memberId": mid,
                    "displayName": c.get("authorLabel") or _member_label(mid),
                    "comments": 0,
                    "open": 0,
                    "block": 0,
                    "warn": 0,
                    "reviewsTouched": set(),
                    "sources": {},
                },
            )
            row["comments"] += 1
            if c.get("status") in _COMMENT_OPEN:
                row["open"] += 1
            sev = c.get("severity") or "NOTE"
            if sev == "BLOCK":
                row["block"] += 1
            elif sev == "WARN":
                row["warn"] += 1
            row["reviewsTouched"].add(r.get("reviewId"))
            src = c.get("source") or "unknown"
            row["sources"][src] = row["sources"].get(src, 0) + 1
    members = []
    for row in by_member.values():
        touched = len(row.pop("reviewsTouched"))
        row["reviewsTouched"] = touched
        members.append(row)
    members.sort(key=lambda x: (-x["comments"], x["memberId"]))
    return {"updatedAt": _now(), "byMember": members, "byTargetType": by_type}


def _import_outbox_comment(review: dict, payload: dict, *, track: str, task_id: str, path: str) -> bool:
    verdict = str(payload.get("verdict") or "").upper()
    output = (payload.get("output") or "").strip()
    if not output and not verdict:
        return False
    from contract_lib import REVIEWERS  # noqa: E402

    meta = REVIEWERS.get(track, {})
    author = meta.get("memberId", f"ag-{track}")
    sev = "BLOCK" if verdict in ("FAIL", "REJECT", "BLOCK", "NO") else "NOTE"
    if verdict in ("PASS", "APPROVE", "LGTM", "OK"):
        sev = "INFO"
    body = output or f"verdict={verdict}"
    cat = "architecture" if track == "sr" else "implementation"
    return _append_if_new(
        review,
        author=author,
        author_kind="ag",
        body=body,
        severity=sev,
        category=cat,
        source="outbox",
        source_ref=path,
        location={"layer": track.upper(), "taskId": task_id},
        status="fixed" if verdict in ("PASS", "APPROVE", "LGTM", "OK") else "open",
    )


def _append_if_new(review: dict, **fields) -> bool:
    entry = {
        "commentId": _comment_id(),
        "ts": fields.get("ts") or _now(),
        **fields,
        "authorKind": fields.get("author_kind") or fields.get("authorKind") or "human",
        "sourceRef": fields.get("source_ref") or fields.get("sourceRef"),
        "authorLabel": _member_label(fields.get("author", "")),
        "resolvedAt": _now() if fields.get("status") in _COMMENT_CLOSED else None,
        "resolvedBy": fields.get("author") if fields.get("status") in _COMMENT_CLOSED else None,
        "resolution": fields.get("resolution"),
    }
    entry.pop("author_kind", None)
    entry.pop("source_ref", None)
    entry["dedupeKey"] = _dedupe_key(entry)
    keys = {c.get("dedupeKey") for c in review.get("comments") or []}
    if entry["dedupeKey"] in keys:
        return False
    if review.get("roundWorkflow"):
        _stamp_comment_round(entry, review)
    review.setdefault("comments", []).append(entry)
    return True


def sync_contract_review(contract_id: str) -> dict:
    from contract_lib import REVIEWERS, check_review_deliverable, load_contract  # noqa: E402

    c = load_contract(contract_id)
    rid = _review_id_for("contract", contract_id)
    title = f"契约评审 · {contract_id}"
    review = create_review(
        target_type="contract",
        target_id=contract_id,
        title=title,
        target_ref=f"data/contracts/active/{contract_id}.yaml",
        reviewers=[
            {"track": "sr", **{k: REVIEWERS["sr"][k] for k in ("memberId", "displayName", "role")}},
            {"track": "ar", **{k: REVIEWERS["ar"][k] for k in ("memberId", "displayName", "role")}},
        ],
    )
    wf = c.get("workflow") or {}
    review["contractPhase"] = wf.get("phase")
    review["contractReviews"] = wf.get("reviews")
    for note in wf.get("reviewNotes") or []:
        _append_if_new(
            review,
            author=note.get("author", "dashboard"),
            author_kind="human" if not str(note.get("author", "")).startswith("ag-") else "ag",
            body=note.get("text", ""),
            severity=note.get("severity", "NOTE"),
            category="general",
            source="contract_note",
            source_ref=f"workflow.reviewNotes",
            location={"layer": note.get("layer")},
            ts=note.get("ts"),
        )
    for track in ("sr", "ar"):
        check = check_review_deliverable(c, track)
        if check.get("path"):
            root = REVIEWERS[track]["bridgeRoot"]
            rel = check["path"]
            p = VC / rel if not str(rel).startswith("/") else Path(rel)
            payload = _load_json(p)
            if payload:
                _import_outbox_comment(
                    review,
                    payload,
                    track=track,
                    task_id=check.get("taskId", ""),
                    path=str(rel),
                )
    review.setdefault("sources", [])
    if "contract" not in review["sources"]:
        review["sources"].append("contract")
    return save_review(review)


def sync_document_review(doc_path: str, *, title: str | None = None) -> dict:
    rel = doc_path.lstrip("/")
    full = VC / rel
    if not full.is_file():
        raise ValueError(f"document not found: {doc_path}")
    slug = Path(rel).stem[:40]
    owner, wo_ref = _owner_for_deliverable(rel)
    reviewers = _default_reviewers_for_wo(wo_ref)
    review = create_review(
        target_type="document",
        target_id=slug,
        title=title or _title_for_document(rel),
        target_ref=rel,
        owner_member_id=owner,
        wo_ref=wo_ref,
        reviewers=reviewers,
    )
    _import_document_outbox(review, rel, wo_ref)
    save_review(review)
    try:
        from review_marker_lib import import_markers_into_review  # noqa: E402

        import_markers_into_review(review["reviewId"], rel)
    except Exception:
        pass
    return load_review(review["reviewId"])


_ROUND_PHASE_COLLECTING = "collecting"
_ROUND_PHASE_AWAITING_AUTHOR = "awaiting_author"


def _doc_binding(target_ref: str | None) -> dict:
    """文档版本 + 内容哈希，供意见与正文同版本绑定。"""
    if not target_ref:
        return {"version": None, "contentHash": None}
    full = VC / target_ref.lstrip("/")
    if not full.is_file():
        return {"version": None, "contentHash": None}
    text = full.read_text(encoding="utf-8")
    digest = hashlib.sha256(text.encode()).hexdigest()[:16]
    version = None
    m = re.search(r"\|\s*版本\s*\|\s*([^|\n]+)", text)
    if m:
        version = m.group(1).strip()
    if not version:
        m2 = re.search(r"(V\d+(?:\.\d+)?(?:\s*·\s*TR\d+)?)", text[:800])
        version = m2.group(1).strip() if m2 else None
    return {"version": version, "contentHash": digest, "targetRef": target_ref.lstrip("/")}


def _required_submitters(review: dict) -> list[str]:
    """本轮须点「提交」的专家 = reviewers 全员 + 文档类加 VP/总裁。"""
    ids: list[str] = []
    for r in review.get("reviewers") or []:
        mid = r.get("memberId")
        if mid and mid not in ids:
            ids.append(mid)
    if review.get("targetType") == "document":
        for h in ("human-vp", "human-ceo"):
            if h not in ids:
                ids.append(h)
    return ids


def _ensure_round_workflow(review: dict) -> dict:
    """初始化/迁移轮次闸门（全员提交 → 作者修改）。"""
    wf = review.get("roundWorkflow")
    if not wf:
        rounds = review.get("rounds") or []
        phase = _ROUND_PHASE_AWAITING_AUTHOR if review.get("status") == "awaiting_author" else _ROUND_PHASE_COLLECTING
        if phase == _ROUND_PHASE_AWAITING_AUTHOR and rounds:
            round_no = int(rounds[-1].get("round", len(rounds)))
        else:
            round_no = len(rounds) + 1
        wf = {
            "roundNumber": round_no,
            "phase": phase,
            "docBinding": _doc_binding(review.get("targetRef")),
            "requiredSubmitters": _required_submitters(review),
            "submissions": {},
        }
        review["roundWorkflow"] = wf
    else:
        wf.setdefault("submissions", {})
        wf["requiredSubmitters"] = _required_submitters(review)
        wf.setdefault("docBinding", _doc_binding(review.get("targetRef")))
        wf.setdefault("phase", _ROUND_PHASE_COLLECTING)
        wf.setdefault("roundNumber", len(review.get("rounds") or []) + 1)
    return review


def refresh_review_doc_binding(review_id: str) -> dict:
    """读取评审时刷新 docBinding，避免看板仍显示旧版文档版本/hash。"""
    review = _ensure_round_workflow(load_review(review_id))
    if review.get("targetType") == "document" and review.get("targetRef"):
        review["roundWorkflow"]["docBinding"] = _doc_binding(review["targetRef"])
        review["updatedAt"] = _now()
        return save_review(review)
    return review


def _round_phase(review: dict) -> str:
    wf = review.get("roundWorkflow") or {}
    if review.get("status") == "awaiting_author":
        return _ROUND_PHASE_AWAITING_AUTHOR
    return wf.get("phase") or _ROUND_PHASE_COLLECTING


def _assert_can_add_comment(review: dict) -> None:
    if _round_phase(review) == _ROUND_PHASE_AWAITING_AUTHOR:
        raise ValueError("作者修改中（awaiting_author）：本轮已关闭收意见，请等作者改完并「开启下一轮」后再添加")


def _stamp_comment_round(c: dict, review: dict) -> None:
    wf = review.get("roundWorkflow") or {}
    bind = wf.get("docBinding") or _doc_binding(review.get("targetRef"))
    c["reviewRound"] = wf.get("roundNumber", 1)
    c["docVersion"] = bind.get("version")
    c["docContentHash"] = bind.get("contentHash")


def submit_review_round(review_id: str, *, by: str, note: str = "") -> dict:
    """评审专家各自点「本轮提交」；全员提交后才进入作者修改并派发。"""
    review = _ensure_round_workflow(load_review(review_id))
    if _round_phase(review) == _ROUND_PHASE_AWAITING_AUTHOR:
        raise ValueError("当前为作者修改阶段，不能重复提交本轮。请作者改完后点「开启下一轮」。")

    owner = review.get("ownerMemberId")
    if not owner and review.get("targetRef"):
        owner, wo_ref = _owner_for_deliverable(review["targetRef"])
        if owner:
            review["ownerMemberId"] = owner
            if wo_ref:
                review["woRef"] = wo_ref
    if not review.get("ownerMemberId"):
        raise ValueError(
            "未登记作者（ownerMemberId）。请点「同步」或确认该文档已关联工单 deliverable。"
        )
    owner = review["ownerMemberId"]

    required = review["roundWorkflow"]["requiredSubmitters"]
    if by not in required:
        raise ValueError(f"仅本轮评审专家可提交：{', '.join(_member_label(x) for x in required)}")

    reviewer_kind = "content"
    for r in review.get("reviewers") or []:
        if r.get("memberId") == by:
            reviewer_kind = r.get("reviewerKind") or "content"
            break
    if reviewer_kind == "process_audit" and not note.strip():
        note = "过程审计：本轮评审流程与质量门禁已核对"

    open_comments = [
        c for c in review.get("comments") or [] if c.get("status") in _COMMENT_OPEN
    ]

    wf = review["roundWorkflow"]
    wf["submissions"][by] = {
        "at": _now(),
        "note": note,
        "memberLabel": _member_label(by),
    }
    pending = [m for m in required if m not in wf["submissions"]]
    if pending:
        review["status"] = "in_progress"
        saved = save_review(review)
        return {
            **saved,
            "gateClosed": False,
            "pendingSubmitters": pending,
            "pendingLabels": [_member_label(m) for m in pending],
            "submittedCount": len(wf["submissions"]),
            "requiredCount": len(required),
        }

    round_no = wf["roundNumber"]
    bind = wf.get("docBinding") or {}
    lines = []
    for c in sorted(open_comments, key=lambda x: _SEV_ORDER.get(x.get("severity", "NOTE"), 9)):
        loc = (c.get("location") or {}).get("file") or ""
        dv = c.get("docVersion") or bind.get("version") or "—"
        lines.append(
            f"- [{c.get('severity')}] {c.get('authorLabel', c.get('author'))}"
            f" · 轮{ c.get('reviewRound', round_no)} · 文档{dv}"
            f"{(' · ' + loc) if loc else ''}: {(c.get('body') or '')[:400]}"
        )
    target = review.get("targetRef") or review.get("targetId") or ""
    doc_ver = bind.get("version") or "见正文"
    prompt = (
        f"【集成评审·第{round_no}轮·请作者处理】\n"
        f"标的：{review.get('title')}\n"
        f"路径：{target}\n"
        f"文档版本：{doc_ver} · hash={bind.get('contentHash', '—')}\n"
        f"评审：{review_id}\n"
        f"评审专家已全部提交本轮。\n"
        f"{('说明：' + note + chr(10)) if note else ''}"
        f"开放意见 {len(open_comments)} 条（逐条修复或回复；章节可能已变，以意见正文+轮次为准）：\n"
        + "\n".join(lines)
        + "\n\n改完交付件后请升版本号；VP/作者在评审台点「作者改完·开启下一轮」。"
    )
    dispatch: dict = {"ok": False, "skipped": True, "reason": "dispatch_unavailable"}
    try:
        from ag_dispatch import dispatch_task  # noqa: E402

        task_id = f"review-round-{review_id}-r{round_no}"
        dispatch = dispatch_task(
            member_id=owner,
            prompt=prompt,
            task_id=task_id,
            source="review_round",
            task_type="deep_review",
        )
    except Exception as e:
        dispatch = {"ok": False, "error": str(e)}

    review.setdefault("rounds", []).append(
        {
            "round": round_no,
            "submittedAt": _now(),
            "submittedBy": by,
            "submissions": dict(wf["submissions"]),
            "note": note,
            "openCount": len(open_comments),
            "docBinding": bind,
            "taskId": dispatch.get("taskId") if isinstance(dispatch, dict) else None,
            "dispatch": dispatch,
        }
    )
    review["status"] = "awaiting_author"
    wf["phase"] = _ROUND_PHASE_AWAITING_AUTHOR
    saved = save_review(review)
    return {**saved, "gateClosed": True, "pendingSubmitters": [], "dispatch": dispatch}


def reopen_review_round(review_id: str, *, by: str, note: str = "") -> dict:
    """作者改完 → 绑定新文档版本，开启下一轮收意见。"""
    review = _ensure_round_workflow(load_review(review_id))
    if _round_phase(review) != _ROUND_PHASE_AWAITING_AUTHOR:
        raise ValueError("仅作者修改阶段可开启下一轮（当前非 awaiting_author）")
    owner = review.get("ownerMemberId")
    if by != owner and not str(by).startswith("human-"):
        raise ValueError("仅作者或人（VP/总裁）可开启下一轮")

    wf = review["roundWorkflow"]
    wf["roundNumber"] = int(wf.get("roundNumber", 1)) + 1
    wf["phase"] = _ROUND_PHASE_COLLECTING
    wf["submissions"] = {}
    wf["docBinding"] = _doc_binding(review.get("targetRef"))
    wf.pop("reopenedAt", None)
    wf["reopenedAt"] = _now()
    wf["reopenedBy"] = by
    wf["reopenNote"] = note
    review["status"] = "open"
    return save_review(review)


def sync_code_review(file_path: str, *, title: str | None = None) -> dict:
    rel = file_path.lstrip("/")
    full = VC / rel
    if not full.is_file():
        raise ValueError(f"code file not found: {file_path}")
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", rel)[:40]
    review = create_review(
        target_type="code",
        target_id=slug,
        title=title or f"代码评审 · {rel}",
        target_ref=rel,
    )
    return save_review(review)


def sync_issue_review(issue_id: str) -> dict:
    fp = ISSUES_DIR / f"{issue_id}.json"
    issue = _load_json(fp)
    if not issue:
        raise ValueError(f"unknown issue: {issue_id}")
    review = create_review(
        target_type="issue",
        target_id=issue_id,
        title=f"问题评审 · {issue.get('title', issue_id)}",
        target_ref=f"data/issues/{issue_id}.json",
    )
    sev = (issue.get("severity") or "P3").upper()
    map_sev = {"P0": "BLOCK", "P1": "BLOCK", "P2": "WARN", "P3": "NOTE"}.get(sev, "NOTE")
    _append_if_new(
        review,
        author=issue.get("assigned_to") or "issue_flow",
        author_kind="ag",
        body=issue.get("title", "") + "\n" + (issue.get("proposed_fix") or ""),
        severity=map_sev,
        category="defect",
        source="issue",
        source_ref=issue_id,
        status="open" if issue.get("status") not in ("closed",) else "fixed",
        resolution="closed" if issue.get("status") == "closed" else None,
    )
    for h in (issue.get("history") or [])[-5:]:
        action = h.get("action", "")
        if "fail" in action:
            mid, kind, label = _resolve_actor(h.get("by", "system"))
            if _append_if_new(
                review,
                author=mid,
                author_kind=kind,
                body=json.dumps(h, ensure_ascii=False)[:500],
                severity="WARN",
                category="defect",
                source="issue_history",
                source_ref=issue_id,
            ):
                review["comments"][-1]["authorLabel"] = label
    for c in review.get("comments") or []:
        _normalize_comment_actor(c)
    return save_review(review)


def normalize_all_review_actors() -> int:
    """修正历史评审里系统脚本署名（pm-openclaw-wake 等）。"""
    n = 0
    for fp in list_review_files():
        r = _load_json(fp)
        if not r:
            continue
        changed = False
        for c in r.get("comments") or []:
            before = (c.get("author"), c.get("authorKind"), c.get("authorLabel"))
            _normalize_comment_actor(c)
            after = (c.get("author"), c.get("authorKind"), c.get("authorLabel"))
            if before != after:
                changed = True
                n += 1
        if changed:
            save_review(r)
    return n


def sync_all_reviews() -> dict:
    synced: list[str] = []
    errors: list[dict] = []
    if CONTRACTS_DIR.is_dir():
        for fp in CONTRACTS_DIR.glob("*.yaml"):
            cid = fp.stem
            try:
                sync_contract_review(cid)
                synced.append(f"contract:{cid}")
            except Exception as e:
                errors.append({"target": cid, "error": str(e)})
    if ISSUES_DIR.is_dir():
        for fp in ISSUES_DIR.glob("ISSUE-*.json"):
            iid = fp.stem
            try:
                if (_load_json(fp) or {}).get("status") != "closed":
                    sync_issue_review(iid)
                    synced.append(f"issue:{iid}")
            except Exception as e:
                errors.append({"target": iid, "error": str(e)})
    deliverables = [
        "docs/03-ipd/VC-V1-需求分析和系统设计.md",
        "docs/03-ipd/VC-V1-架构设计.md",
        "docs/03-ipd/TR1-检查单_草案.md",
        "docs/03-ipd/heartbeat-wo-特性设计_V1.md",
    ]
    for rel in deliverables:
        if (VC / rel).is_file():
            try:
                sync_document_review(rel)
                synced.append(f"document:{rel}")
            except Exception as e:
                errors.append({"target": rel, "error": str(e)})
    actors_fixed = normalize_all_review_actors()
    stats = compute_ag_contribution_stats()
    stats_path = VC / "data" / "ag-review-contributions.json"
    _save_json_atomic(stats_path, stats)
    return {
        "ok": len(errors) == 0,
        "synced": synced,
        "errors": errors,
        "actorsNormalized": actors_fixed,
        "ts": _now(),
        "agContributions": stats,
    }


def mirror_comment_to_contract(review: dict, comment: dict) -> None:
    if review.get("targetType") != "contract":
        return
    from contract_lib import add_review_note  # noqa: E402

    if comment.get("source") == "contract_note":
        return
    layer = (comment.get("location") or {}).get("layer") or "or"
    add_review_note(
        review["targetId"],
        layer=str(layer).lower() if layer else "or",
        text=comment.get("body", ""),
        author=comment.get("author", "dashboard"),
        severity=comment.get("severity", "NOTE"),
    )
