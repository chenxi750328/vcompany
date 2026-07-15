#!/usr/bin/env python3
"""工单系统 — 读写、IPD 需求图、管理 DAG、进度灯、项目 rollup（含问题单 kind=issue）。"""
from __future__ import annotations

import fnmatch
import json
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

VC = Path("/home/cx/vcompany")
WO_DIR = VC / "data" / "work-orders"
PROJECTS = VC / "data" / "projects"
CONTRACTS = VC / "data" / "contracts" / "active"
SCRIPTS = VC / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

_TRAFFIC_RANK = {"red": 0, "yellow": 1, "green": 2}
_DIM_LABEL = {
    "quality": "质量",
    "progress": "进度",
    "cost": "成本",
    "gate": "闸门",
    "dependency": "依赖",
    "scope": "范围",
}
_DIM_RANK = {"quality": 0, "dependency": 1, "cost": 2, "gate": 3, "progress": 4, "scope": 5}
_KIND_LABEL = {
    "req": "需求",
    "design": "设计",
    "dev": "开发",
    "mgmt": "管理",
    "qa": "验证",
    "issue": "问题",
    "infra": "基础设施",
}

DEFAULT_PROJECT = "vcompany-v1"

# 问题单 ID → 开发契约（可选挂接）
_ISSUE_CONTRACT: dict[str, str] = {
    "ISSUE-20260608-FLOWTEST": "ag-dispatch-v1",
}


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _contract_phase(contract_id: str | None) -> str | None:
    if not contract_id:
        return None
    p = CONTRACTS / f"{contract_id}.yaml"
    if not p.is_file():
        return None
    try:
        import yaml

        c = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        return (c.get("workflow") or {}).get("phase")
    except Exception:
        return None


def traffic_for_issue(issue: dict) -> str:
    status = (issue.get("status") or "pending").lower()
    sev = (issue.get("severity") or "P3").upper()
    if status in ("closed",):
        return "green"
    if "fail" in status:
        return "red"
    if sev in ("P0", "P1") and status not in ("closed",):
        return "red"
    if sev == "P2":
        return "yellow"
    return "yellow"


def traffic_for_work_order(wo: dict) -> str:
    if wo.get("kind") == "issue":
        return traffic_for_issue(wo)
    status = (wo.get("status") or "draft").lower()
    kind = wo.get("kind")
    if status in ("blocked", "rejected", "failed", "fail"):
        return "red"
    if kind == "dev":
        cref = (wo.get("links") or {}).get("contractRef")
        phase = _contract_phase(cref)
        if phase in ("done",):
            return "green"
        if phase in ("baseline",) and status in ("done", "executing"):
            return "green"
        if phase in ("executing",):
            return "yellow"
        if phase in ("sr_review", "ar_review", "in_review"):
            return "yellow"
    if status in ("done", "closed", "baseline"):
        return "green"
    if status in ("draft", "in_review", "sr_review", "ar_review", "executing", "pending", "fix_in_progress", "dispatched"):
        return "yellow"
    return "yellow"


def rollup_traffic(items: list[str]) -> str:
    if not items:
        return "green"
    worst = min(_TRAFFIC_RANK.get(t, 1) for t in items)
    for name, rank in _TRAFFIC_RANK.items():
        if rank == worst:
            return name
    return "yellow"


def _parse_due(plan: dict | None) -> date | None:
    due = (plan or {}).get("dueAt")
    if not due:
        return None
    try:
        return datetime.strptime(str(due)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _cause(dimension: str, detail: str, *, severity: str = "yellow") -> dict:
    return {
        "dim": dimension,
        "label": _DIM_LABEL.get(dimension, dimension),
        "detail": detail,
        "severity": severity,
    }


def diagnose_traffic_causes(
    wo: dict,
    wo_by_id: dict[str, dict] | None = None,
    *,
    today: date | None = None,
) -> list[dict]:
    """非绿灯归因：质量 / 进度 / 成本 / 闸门 / 依赖 / 范围。"""
    today = today or date.today()
    traffic = wo.get("traffic") or traffic_for_work_order(wo)
    if traffic == "green":
        return []

    status = (wo.get("status") or "").lower()
    kind = wo.get("kind")
    plan = wo.get("plan") or {}
    due = _parse_due(plan)
    done_status = status in ("done", "closed", "baseline")
    overdue = bool(due and due < today and not done_status)
    causes: list[dict] = []

    if wo_by_id:
        for dep in wo.get("dependsOn") or []:
            dep_wo = wo_by_id.get(dep)
            if not dep_wo:
                continue
            dep_traffic = dep_wo.get("traffic") or traffic_for_work_order(dep_wo)
            if dep_traffic == "red":
                causes.append(_cause("dependency", f"前置 {dep} 红灯阻塞", severity="red"))
            elif dep_traffic == "yellow" and status in ("pending", "blocked", "draft"):
                causes.append(_cause("dependency", f"等待前置 {dep} 完成"))

    if status == "blocked":
        causes.append(_cause("dependency", "工单状态 blocked", severity="red"))
    if status in ("rejected", "failed", "fail"):
        causes.append(_cause("quality", f"验收/状态 {status}", severity="red"))

    if kind == "issue":
        sev = (wo.get("severity") or "P3").upper()
        if "fail" in status:
            causes.append(_cause("quality", "问题处理失败", severity="red"))
        elif sev in ("P0", "P1"):
            causes.append(_cause("quality", f"缺陷 {sev} 未关闭", severity="red"))
        elif sev == "P2":
            causes.append(_cause("quality", f"缺陷 {sev} 修复中"))
        elif (wo.get("issueType") or "").lower() in ("governance", "process"):
            causes.append(_cause("progress", "流程/治理验证未完成"))
        else:
            causes.append(_cause("quality", "问题单处理中"))
    elif kind == "dev":
        cref = (wo.get("links") or {}).get("contractRef")
        phase = _contract_phase(cref)
        if phase in ("sr_review", "ar_review", "in_review"):
            causes.append(_cause("gate", f"契约 {cref} 待评审 ({phase})"))
        elif phase in ("draft",) or status == "draft":
            causes.append(_cause("scope", "开发契约未进入评审"))
        elif phase in ("executing",) or status == "executing":
            causes.append(_cause("progress", f"开发执行中 · 契约 phase={phase or 'executing'}"))
        elif phase not in ("done", "baseline", None):
            causes.append(_cause("progress", f"契约 {cref} · phase={phase}"))
        budget = plan.get("costBudgetCny")
        if budget is not None and wo.get("costOverrun"):
            causes.append(_cause("cost", "开发成本超预算", severity="red"))
    elif kind in ("req", "design"):
        if status in ("draft",):
            causes.append(_cause("scope", f"{_KIND_LABEL.get(kind, kind)}草案未基线"))
        elif status in ("in_review", "sr_review", "ar_review"):
            causes.append(_cause("gate", "待评审/签批"))
        elif status in ("executing", "pending"):
            causes.append(_cause("progress", "进行中未完成"))
    elif kind == "mgmt":
        if plan.get("costBudgetRef") or (wo.get("links") or {}).get("costSummary"):
            if wo.get("costOverrun"):
                causes.append(_cause("cost", "管理成本超预算/帽", severity="red"))
            elif status not in done_status:
                causes.append(_cause("cost", "成本/资源计划待核对"))
        if overdue:
            causes.append(_cause("progress", f"管理节点逾期 (计划 {due})", severity="red" if traffic == "red" else "yellow"))
        elif status in ("pending", "draft"):
            causes.append(_cause("progress", "管理工单待完成"))
    else:
        if status in ("draft", "pending", "executing", "fix_in_progress", "dispatched"):
            causes.append(_cause("progress", f"状态 {status}"))

    if overdue and not any(c["dim"] == "progress" for c in causes):
        causes.append(
            _cause("progress", f"计划到期 {due} 未完成", severity="red" if traffic == "red" else "yellow")
        )

    if not causes:
        causes.append(_cause("progress", f"状态 {status or '—'}"))

    by_dim: dict[str, dict] = {}
    for c in causes:
        dim = c["dim"]
        prev = by_dim.get(dim)
        if not prev or _TRAFFIC_RANK.get(c["severity"], 1) < _TRAFFIC_RANK.get(prev["severity"], 1):
            by_dim[dim] = c
    return sorted(by_dim.values(), key=lambda x: (_DIM_RANK.get(x["dim"], 9), x["dim"]))


def primary_traffic_cause(causes: list[dict], traffic: str) -> dict | None:
    if not causes:
        return None
    ranked = sorted(
        causes,
        key=lambda c: (
            _TRAFFIC_RANK.get(c.get("severity", "yellow"), 1),
            _DIM_RANK.get(c.get("dim", ""), 9),
        ),
    )
    top = ranked[0]
    return {
        "dim": top["dim"],
        "label": top["label"],
        "detail": top["detail"],
        "traffic": traffic,
    }


def aggregate_dim_summary(wos: list[dict]) -> dict[str, dict]:
    summary: dict[str, dict] = {}
    for w in wos:
        if w.get("traffic") == "green":
            continue
        for c in w.get("trafficCauses") or []:
            dim = c["dim"]
            bucket = summary.setdefault(
                dim,
                {"label": c["label"], "red": 0, "yellow": 0, "workOrderIds": []},
            )
            sev = c.get("severity", "yellow")
            if sev == "red":
                bucket["red"] += 1
            else:
                bucket["yellow"] += 1
            wid = w.get("id")
            if wid and wid not in bucket["workOrderIds"]:
                bucket["workOrderIds"].append(wid)
    return dict(sorted(summary.items(), key=lambda kv: (_DIM_RANK.get(kv[0], 9), kv[0])))


def project_primary_dims(dim_summary: dict[str, dict]) -> list[dict]:
    rows: list[dict] = []
    for dim, bucket in dim_summary.items():
        weight = bucket["red"] * 3 + bucket["yellow"]
        rows.append({**bucket, "dim": dim, "weight": weight})
    rows.sort(key=lambda x: (-x["weight"], _DIM_RANK.get(x["dim"], 9)))
    return rows


def _decorate(wo: dict, wo_by_id: dict[str, dict] | None = None) -> dict:
    wo = dict(wo)
    wo["traffic"] = traffic_for_work_order(wo)
    wo["kindLabel"] = _KIND_LABEL.get(wo.get("kind", ""), wo.get("kind"))
    causes = diagnose_traffic_causes(wo, wo_by_id)
    wo["trafficCauses"] = causes
    wo["trafficDims"] = [c["dim"] for c in causes]
    wo["trafficCause"] = primary_traffic_cause(causes, wo["traffic"])
    return wo


def issue_to_work_order(issue: dict, project_id: str = DEFAULT_PROJECT) -> dict:
    iid = issue.get("id", "")
    cref = _ISSUE_CONTRACT.get(iid) or (issue.get("links") or {}).get("contractRef")
    return {
        "id": iid,
        "kind": "issue",
        "title": issue.get("title", ""),
        "status": issue.get("status", "pending"),
        "projectId": project_id,
        "severity": issue.get("severity", "P3"),
        "issueType": issue.get("issueType"),
        "ipdRef": issue.get("ipdRef"),
        "dependsOn": issue.get("dependsOn") or [],
        "owner": {
            "memberId": issue.get("assigned_to"),
            "displayName": issue.get("persona") or issue.get("assigned_to"),
        },
        "plan": {},
        "links": {
            "issuePath": f"data/issues/{iid}.json",
            "issueUi": "/dashboard/issues.html",
            "contractRef": cref,
            "contractUi": "/dashboard/task-contracts.html" if cref else None,
        },
        "source": "issue_flow",
        "templateRef": "docs/templates/问题单模板.md",
        "component": issue.get("component"),
        "updatedAt": issue.get("discoveredAt") or issue.get("registeredAt"),
    }


def list_issues_as_work_orders(project_id: str | None = None) -> list[dict]:
    from issue_flow import list_issues

    rows: list[dict] = []
    for issue in list_issues():
        wo = issue_to_work_order(issue, project_id or DEFAULT_PROJECT)
        if project_id and wo.get("projectId") != project_id:
            continue
        rows.append(wo)
    return rows


def list_work_orders(project_id: str | None = None) -> list[dict]:
    by_id: dict[str, dict] = {}
    for fp in sorted(WO_DIR.glob("WO-*.json")):
        try:
            wo = _load_json(fp)
        except json.JSONDecodeError:
            continue
        if project_id and wo.get("projectId") != project_id:
            continue
        by_id[wo["id"]] = wo
    for wo in list_issues_as_work_orders(project_id):
        by_id[wo["id"]] = wo
    return sorted((_decorate(by_id[i], by_id) for i in by_id), key=lambda w: w.get("id", ""))


def load_work_order(wo_id: str) -> dict:
    if wo_id.startswith("ISSUE-"):
        project_id = DEFAULT_PROJECT
        wos = list_work_orders(project_id)
        for w in wos:
            if w["id"] == wo_id:
                return w
        raise ValueError(f"unknown issue work order: {wo_id}")
    wos = list_work_orders()
    for w in wos:
        if w["id"] == wo_id:
            return w
    p = WO_DIR / f"{wo_id}.json"
    if not p.is_file():
        raise ValueError(f"unknown work order: {wo_id}")
    by_id = {wo_id: _load_json(p)}
    return _decorate(by_id[wo_id], by_id)


def load_project(project_id: str) -> dict:
    p = PROJECTS / f"{project_id}.json"
    if not p.is_file():
        raise ValueError(f"unknown project: {project_id}")
    return _load_json(p)


def _wo_map(project_id: str) -> dict[str, dict]:
    return {w["id"]: w for w in list_work_orders(project_id)}


def _enrich_node(node: dict, wo_by_id: dict[str, dict]) -> dict:
    wo_ids = node.get("workOrderIds") or []
    wos = [wo_by_id[i] for i in wo_ids if i in wo_by_id]
    lights = [w["traffic"] for w in wos]
    child_nodes = [_enrich_node(c, wo_by_id) for c in node.get("children") or []]
    child_lights = [c["traffic"] for c in child_nodes]
    traffic = rollup_traffic(lights + child_lights)
    return {
        **node,
        "workOrders": [
            {
                "id": w["id"],
                "kind": w["kind"],
                "title": w["title"],
                "status": w["status"],
                "traffic": w["traffic"],
                "severity": w.get("severity"),
                "trafficCause": w.get("trafficCause"),
                "trafficDims": w.get("trafficDims"),
            }
            for w in wos
        ],
        "traffic": traffic,
        "trafficCauses": _rollup_node_causes(wos, child_nodes),
        "trafficCause": _rollup_node_primary_cause(wos, child_nodes, traffic),
        "children": child_nodes,
    }


def _rollup_node_causes(wos: list[dict], children: list[dict]) -> list[dict]:
    by_dim: dict[str, dict] = {}
    for w in wos:
        for c in w.get("trafficCauses") or []:
            dim = c["dim"]
            prev = by_dim.get(dim)
            if not prev or _TRAFFIC_RANK.get(c["severity"], 1) < _TRAFFIC_RANK.get(prev["severity"], 1):
                by_dim[dim] = dict(c)
    for child in children:
        for c in child.get("trafficCauses") or []:
            dim = c["dim"]
            prev = by_dim.get(dim)
            if not prev or _TRAFFIC_RANK.get(c["severity"], 1) < _TRAFFIC_RANK.get(prev["severity"], 1):
                by_dim[dim] = dict(c)
    return sorted(by_dim.values(), key=lambda x: (_DIM_RANK.get(x["dim"], 9), x["dim"]))


def _rollup_node_primary_cause(wos: list[dict], children: list[dict], traffic: str) -> dict | None:
    pool: list[dict] = []
    for w in wos:
        pool.extend(w.get("trafficCauses") or [])
    for child in children:
        pool.extend(child.get("trafficCauses") or [])
    return primary_traffic_cause(pool, traffic)


def requirements_view(project_id: str) -> dict:
    proj = load_project(project_id)
    wo_by_id = _wo_map(project_id)
    graph = proj.get("ipdGraph") or {}
    tree = _enrich_node(
        {
            "layer": "or",
            "id": graph.get("orId"),
            "title": graph.get("title"),
            "mapsToOr": graph.get("mapsToOr"),
            "workOrderIds": graph.get("workOrderIds") or [],
            "children": graph.get("children") or [],
        },
        wo_by_id,
    )
    issue_wos = [w for w in wo_by_id.values() if w.get("kind") == "issue" and w["traffic"] != "green"]
    req_graph = build_req_graph(project_id)
    cross_links = [e for e in req_graph.get("edges") or [] if e.get("type") == "mapsTo"]
    return {
        "projectId": project_id,
        "title": proj.get("title"),
        "graphModel": "DAG",
        "tree": tree,
        "reqGraph": {
            "nodeCount": len(req_graph.get("nodes") or []),
            "edgeCount": len(req_graph.get("edges") or []),
            "crossLinks": cross_links,
        },
        "openIssues": [{"id": w["id"], "traffic": w["traffic"], "title": w["title"]} for w in issue_wos],
    }


def project_rollup(project_id: str) -> dict:
    proj = load_project(project_id)
    wos = list_work_orders(project_id)
    wo_by_id = {w["id"]: w for w in wos}
    lights = [w["traffic"] for w in wos]
    risks: list[dict] = []
    for w in wos:
        if w["traffic"] == "red":
            risks.append(
                {
                    "type": "issue" if w.get("kind") == "issue" else "work_order",
                    "id": w["id"],
                    "title": w.get("title"),
                    "severity": w.get("severity"),
                    "trafficCause": w.get("trafficCause"),
                }
            )
        for dep in w.get("dependsOn") or []:
            if dep in wo_by_id and wo_by_id[dep]["traffic"] == "red":
                risks.append(
                    {
                        "type": "dependency",
                        "id": w["id"],
                        "blockedBy": dep,
                        "trafficCause": {"dim": "dependency", "label": "依赖", "detail": f"被 {dep} 阻塞"},
                    }
                )

    milestones = []
    mb_path = VC / "data" / "ipd-milestones.json"
    if mb_path.is_file():
        try:
            mb = _load_json(mb_path)
            for t in mb.get("tracks") or []:
                milestones.append({"trackId": t.get("trackId"), "title": t.get("title"), "status": t.get("status")})
        except json.JSONDecodeError:
            pass

    by_kind: dict[str, int] = {}
    for w in wos:
        k = w.get("kind", "?")
        by_kind[k] = by_kind.get(k, 0) + 1

    done = sum(1 for w in wos if w["traffic"] == "green")
    open_issues = [w for w in wos if w.get("kind") == "issue" and w["traffic"] != "green"]
    return {
        "projectId": project_id,
        "title": proj.get("title"),
        "traffic": rollup_traffic(lights),
        "workOrderCount": len(wos),
        "workOrdersDone": done,
        "workOrdersByKind": by_kind,
        "workOrders": wos,
        "openIssueCount": len(open_issues),
        "openIssues": [{"id": w["id"], "traffic": w["traffic"], "severity": w.get("severity")} for w in open_issues],
        "plan": proj.get("plan"),
        "workflowRefs": proj.get("workflowRefs"),
        "risks": risks,
        "milestones": milestones[:8],
        "burndownHint": (proj.get("plan") or {}).get("burndownRef"),
    }


_LAYER_ORDER = ("or", "ft", "sr", "ar")
_LAYER_LABEL = {"or": "OR", "ft": "FT", "sr": "SR", "ar": "AR"}
_SEV_RANK = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}


def _flatten_ipd(node: dict, path: list[dict] | None = None) -> list[dict]:
    path = path or []
    seg = {
        "layer": node.get("layer") or "or",
        "id": node.get("id"),
        "title": node.get("title"),
        "traffic": node.get("traffic"),
    }
    cur_path = path + [seg]
    rows = [
        {
            "node": node,
            "path": cur_path,
            "depth": len(path),
            "layer": seg["layer"],
        }
    ]
    for child in node.get("children") or []:
        rows.extend(_flatten_ipd(child, cur_path))
    return rows


def _bottleneck_sort_key(item: dict) -> tuple:
    traffic = item.get("traffic", "yellow")
    sev = (item.get("severity") or "P3").upper()
    return (_TRAFFIC_RANK.get(traffic, 1), _SEV_RANK.get(sev, 9), item.get("id", ""))


def project_health_overview(project_id: str) -> dict:
    """项目健康驾驶舱：IPD 链短板、瓶颈工单、依赖阻塞、类型热力。"""
    req = requirements_view(project_id)
    rollup = project_rollup(project_id)
    tree = req["tree"]
    flat = _flatten_ipd(tree)

    layer_buckets: dict[str, list[str]] = {k: [] for k in _LAYER_ORDER}
    for row in flat:
        layer = row["layer"]
        if layer in layer_buckets:
            layer_buckets[layer].append(row["node"]["traffic"])

    pipeline = [
        {
            "layer": layer,
            "label": _LAYER_LABEL[layer],
            "traffic": rollup_traffic(layer_buckets[layer]),
            "nodeCount": len(layer_buckets[layer]),
        }
        for layer in _LAYER_ORDER
        if layer_buckets[layer]
    ]

    weakest: dict[str, Any] | None = None
    for row in flat:
        traffic = row["node"]["traffic"]
        rank = _TRAFFIC_RANK.get(traffic, 1)
        depth = row["depth"]
        if weakest is None:
            weakest = {
                "layer": row["layer"],
                "layerLabel": _LAYER_LABEL.get(row["layer"], row["layer"]),
                "id": row["node"].get("id"),
                "title": row["node"].get("title"),
                "traffic": traffic,
                "depth": depth,
                "path": row["path"],
                "workOrders": row["node"].get("workOrders") or [],
                "reason": None,
            }
            continue
        w_rank = _TRAFFIC_RANK.get(weakest["traffic"], 1)
        if rank < w_rank or (rank == w_rank and depth > weakest["depth"]):
            weakest = {
                "layer": row["layer"],
                "layerLabel": _LAYER_LABEL.get(row["layer"], row["layer"]),
                "id": row["node"].get("id"),
                "title": row["node"].get("title"),
                "traffic": traffic,
                "depth": depth,
                "path": row["path"],
                "workOrders": row["node"].get("workOrders") or [],
                "reason": None,
            }

    wo_by_id = {w["id"]: w for w in rollup["workOrders"]}
    dim_summary = aggregate_dim_summary(rollup["workOrders"])
    primary_dims = project_primary_dims(dim_summary)
    bottlenecks: list[dict] = []
    for w in rollup["workOrders"]:
        if w["traffic"] not in ("red", "yellow"):
            continue
        tc = w.get("trafficCause") or {}
        detail = tc.get("detail") or w.get("status")
        label = tc.get("label")
        reason = f"{label}：{detail}" if label else detail
        bottlenecks.append(
            {
                "id": w["id"],
                "kind": w.get("kind"),
                "kindLabel": w.get("kindLabel"),
                "title": w.get("title"),
                "traffic": w["traffic"],
                "severity": w.get("severity"),
                "status": w.get("status"),
                "ipdRef": w.get("ipdRef"),
                "trafficCause": w.get("trafficCause"),
                "trafficCauses": w.get("trafficCauses"),
                "trafficDims": w.get("trafficDims"),
                "reason": reason,
            }
        )
    bottlenecks.sort(key=_bottleneck_sort_key)

    blocked_chains: list[dict] = []
    for w in rollup["workOrders"]:
        for dep in w.get("dependsOn") or []:
            if dep not in wo_by_id:
                continue
            blocker = wo_by_id[dep]
            if blocker["traffic"] != "red":
                continue
            blocked_chains.append(
                {
                    "blockedId": w["id"],
                    "blockedTitle": w.get("title"),
                    "blockedKind": w.get("kindLabel") or w.get("kind"),
                    "blockerId": dep,
                    "blockerTitle": blocker.get("title"),
                    "blockerKind": blocker.get("kindLabel") or blocker.get("kind"),
                }
            )

    kind_matrix: dict[str, dict[str, int]] = {}
    for w in rollup["workOrders"]:
        k = w.get("kindLabel") or w.get("kind", "?")
        kind_matrix.setdefault(k, {"red": 0, "yellow": 0, "green": 0})
        t = w.get("traffic", "yellow")
        if t in kind_matrix[k]:
            kind_matrix[k][t] += 1

    mgmt_wos = [
        {
            "id": w["id"],
            "title": w.get("title"),
            "traffic": w["traffic"],
            "status": w.get("status"),
        }
        for w in rollup["workOrders"]
        if w.get("kind") == "mgmt"
    ]

    if weakest and weakest["traffic"] != "green":
        wos_raw: list[dict] = []
        for x in weakest.get("workOrders") or []:
            wid = x["id"] if isinstance(x, dict) else x
            if wid in wo_by_id:
                wos_raw.append(wo_by_id[wid])
            elif isinstance(x, dict):
                wos_raw.append(x)
        node_causes = _rollup_node_causes(wos_raw, [])
        weakest["trafficCauses"] = node_causes
        weakest["trafficCause"] = primary_traffic_cause(node_causes, weakest["traffic"])
        bad = [x for x in weakest["workOrders"] if x.get("traffic") != "green"]
        if bad:
            weakest["reason"] = "、".join(
                f"{x['id']}({(x.get('trafficCause') or {}).get('label') or x.get('kind')})" for x in bad[:4]
            )

    red_n = sum(1 for w in rollup["workOrders"] if w["traffic"] == "red")
    yellow_n = sum(1 for w in rollup["workOrders"] if w["traffic"] == "yellow")
    headlines: list[str] = []
    if primary_dims:
        top = primary_dims[0]
        headlines.append(
            f"主因·{top['label']}：红 {top['red']} / 黄 {top['yellow']}（{len(top['workOrderIds'])} 项工单）"
        )
        if len(primary_dims) > 1:
            others = "、".join(f"{d['label']}({d['red']+d['yellow']})" for d in primary_dims[1:3])
            headlines.append(f"次因：{others}")
    if weakest and weakest["traffic"] != "green":
        bad_wos = [x for x in weakest["workOrders"] if x.get("traffic") != "green"]
        wo_hint = f"（{len(bad_wos)} 项关联工单未绿）" if bad_wos else ""
        node_cause = weakest.get("trafficCause") or {}
        cause_hint = f" · {node_cause['label']}：{node_cause['detail']}" if node_cause.get("label") else ""
        headlines.append(
            f"IPD 短板 {weakest['layerLabel']} · {weakest.get('id') or '—'}{wo_hint}{cause_hint}"
        )
    if red_n:
        headlines.append(f"{red_n} 项红灯工单/问题待处理")
    if blocked_chains:
        headlines.append(f"{len(blocked_chains)} 条依赖被红灯阻塞")
    if not headlines:
        headlines.append("当前无集中风险，各层进度正常")

    risk_score = red_n * 3 + yellow_n + len(blocked_chains) * 2
    if weakest and weakest["traffic"] == "red":
        risk_score += 5
    elif weakest and weakest["traffic"] == "yellow":
        risk_score += 2

    return {
        "projectId": project_id,
        "title": rollup.get("title"),
        "traffic": rollup["traffic"],
        "riskScore": risk_score,
        "headlines": headlines,
        "dimSummary": dim_summary,
        "primaryDims": primary_dims,
        "pipeline": pipeline,
        "weakestLink": weakest,
        "bottlenecks": bottlenecks[:15],
        "blockedChains": blocked_chains,
        "kindMatrix": kind_matrix,
        "mgmtWorkOrders": mgmt_wos,
        "openIssues": rollup.get("openIssues") or [],
        "counts": {
            "total": rollup["workOrderCount"],
            "done": rollup["workOrdersDone"],
            "red": red_n,
            "yellow": yellow_n,
            "green": rollup["workOrderCount"] - red_n - yellow_n,
            "blocked": len(blocked_chains),
        },
        "plan": rollup.get("plan"),
        "ipdTreeTraffic": tree.get("traffic"),
        "dagSummary": project_dag_view(project_id, converge={"lens": "focus"}).get("summary"),
    }


_DONE_STATUS = frozenset({"done", "closed", "baseline"})


def _dep_satisfied(wo: dict) -> bool:
    return wo.get("traffic") == "green" or (wo.get("status") or "").lower() in _DONE_STATUS


def _detect_cycles(edge_pairs: list[tuple[str, str]]) -> list[list[str]]:
    adj: dict[str, list[str]] = {}
    nodes: set[str] = set()
    for a, b in edge_pairs:
        adj.setdefault(a, []).append(b)
        nodes.add(a)
        nodes.add(b)
    cycles: list[list[str]] = []
    visited: set[str] = set()
    stack: set[str] = set()
    path: list[str] = []

    def dfs(n: str) -> None:
        visited.add(n)
        stack.add(n)
        path.append(n)
        for m in adj.get(n, []):
            if m not in visited:
                dfs(m)
            elif m in stack:
                idx = path.index(m)
                cycles.append(path[idx:] + [m])
        path.pop()
        stack.discard(n)

    for n in sorted(nodes):
        if n not in visited:
            dfs(n)
    return cycles


def _load_workflow(project_id: str) -> dict:
    proj = load_project(project_id)
    ref = (proj.get("workflowRefs") or {}).get("ipdTrWorkflow", "data/workflows/ipd-tr-workflow-v1.json")
    path = VC / ref if not str(ref).startswith("/") else Path(ref)
    if not path.is_file():
        return {}
    try:
        return _load_json(path)
    except json.JSONDecodeError:
        return {}


def _match_work_orders(pattern: str, wo_ids: list[str]) -> list[str]:
    pat = (pattern or "").strip()
    if not pat:
        return []
    return sorted(wid for wid in wo_ids if fnmatch.fnmatch(wid, pat))


def build_workflow_spine(project_id: str, wo_by_id: dict[str, dict] | None = None) -> list[dict]:
    """流程规范主轴：WORKFLOW 步骤 ↔ 工单实例（可多匹配）。"""
    wo_by_id = wo_by_id or {w["id"]: w for w in list_work_orders(project_id)}
    wf = _load_workflow(project_id)
    spine: list[dict] = []
    for ph in wf.get("phases") or []:
        for step in ph.get("steps") or []:
            pattern = step.get("workOrderPattern") or ""
            matched = _match_work_orders(pattern, list(wo_by_id.keys()))
            wos = [wo_by_id[i] for i in matched if i in wo_by_id]
            traffic = rollup_traffic([w["traffic"] for w in wos]) if wos else "green"
            spine.append(
                {
                    "phaseId": ph.get("phaseId"),
                    "phaseLabel": ph.get("label"),
                    "stepId": step.get("stepId"),
                    "order": step.get("order"),
                    "title": step.get("title"),
                    "workOrderPattern": pattern,
                    "workOrderIds": matched,
                    "approval": step.get("approval"),
                    "dependsOnSteps": step.get("dependsOn") or [],
                    "traffic": traffic,
                    "workOrders": [
                        {
                            "id": w["id"],
                            "status": w.get("status"),
                            "traffic": w["traffic"],
                        }
                        for w in wos
                    ],
                }
            )
    return spine


def build_mgmt_dag(project_id: str) -> dict:
    """管理视角 DAG：工单节点 + dependsOn 边。"""
    wos = list_work_orders(project_id)
    wo_by_id = {w["id"]: w for w in wos}
    nodes: list[dict] = []
    edges: list[dict] = []
    edge_pairs: list[tuple[str, str]] = []

    for w in wos:
        nodes.append(
            {
                "id": w["id"],
                "kind": w.get("kind"),
                "kindLabel": w.get("kindLabel"),
                "title": w.get("title"),
                "status": w.get("status"),
                "traffic": w["traffic"],
                "owner": (w.get("owner") or {}).get("displayName"),
                "ipdRef": w.get("ipdRef"),
                "ready": False,
            }
        )
        for dep in w.get("dependsOn") or []:
            dep_wo = wo_by_id.get(dep)
            satisfied = _dep_satisfied(dep_wo) if dep_wo else False
            dep_traffic = dep_wo.get("traffic") if dep_wo else "red"
            edge = {
                "from": dep,
                "to": w["id"],
                "type": "dependsOn",
                "satisfied": satisfied,
                "blockerTraffic": dep_traffic,
                "status": "open" if not satisfied else "satisfied",
            }
            if dep_wo and not satisfied and dep_traffic == "yellow":
                edge["status"] = "waiting"
            edges.append(edge)
            edge_pairs.append((dep, w["id"]))

    ready_ids: list[str] = []
    for n in nodes:
        incoming = [e for e in edges if e["to"] == n["id"]]
        n["ready"] = all(e["satisfied"] for e in incoming) and n["traffic"] != "green"
        if n["ready"]:
            ready_ids.append(n["id"])

    cycles = _detect_cycles(edge_pairs)
    open_edges = [e for e in edges if e["status"] != "satisfied"]
    return {
        "schemaVersion": "mgmt-dag-v1",
        "projectId": project_id,
        "nodes": nodes,
        "edges": edges,
        "workflowSpine": build_workflow_spine(project_id, wo_by_id),
        "readyNodeIds": ready_ids,
        "openEdgeCount": len(open_edges),
        "hasCycle": bool(cycles),
        "cycles": cycles,
    }


def _walk_ipd_node(
    node: dict,
    *,
    parent_id: str | None,
    parent_layer: str | None,
    wo_by_id: dict[str, dict],
    nodes: dict[str, dict],
    edges: list[dict],
    baseline: bool,
) -> None:
    nid = node.get("id") or node.get("orId")
    if not nid:
        return
    layer = node.get("layer") or ("or" if parent_id is None else "ft")
    if nid not in nodes:
        nodes[nid] = {
            "id": nid,
            "layer": layer,
            "title": node.get("title"),
            "baseline": baseline,
            "traffic": "green",
            "workOrderIds": list(node.get("workOrderIds") or []),
        }
    if parent_id:
        edges.append({"from": parent_id, "to": nid, "type": "decompose", "baseline": baseline})
    maps_to = node.get("mapsToOr")
    if maps_to and maps_to != nid:
        edges.append({"from": nid, "to": maps_to, "type": "mapsTo", "baseline": baseline})
    wo_lights: list[str] = []
    for wid in node.get("workOrderIds") or []:
        w = wo_by_id.get(wid)
        traffic = w["traffic"] if w else "yellow"
        edges.append({"from": wid, "to": nid, "type": "deliveredBy", "baseline": baseline, "traffic": traffic})
        wo_lights.append(traffic)
    if wo_lights:
        nodes[nid]["traffic"] = rollup_traffic(wo_lights)
    for child in node.get("children") or []:
        _walk_ipd_node(
            child,
            parent_id=nid,
            parent_layer=layer,
            wo_by_id=wo_by_id,
            nodes=nodes,
            edges=edges,
            baseline=baseline,
        )


def _walk_tr2_draft(draft: dict, nodes: dict[str, dict], edges: list[dict]) -> None:
    for or_row in draft.get("p0Ors") or []:
        oid = or_row.get("orId")
        if not oid:
            continue
        if oid not in nodes:
            nodes[oid] = {
                "id": oid,
                "layer": "or",
                "title": or_row.get("title"),
                "baseline": False,
                "traffic": "yellow",
                "workOrderIds": [],
            }
        maps_to = or_row.get("mapsToOr")
        if maps_to:
            edges.append({"from": oid, "to": maps_to, "type": "mapsTo", "baseline": False})
        for ft in or_row.get("fts") or []:
            fid = ft.get("ftId")
            if not fid:
                continue
            nodes.setdefault(
                fid,
                {
                    "id": fid,
                    "layer": "ft",
                    "title": ft.get("title"),
                    "baseline": False,
                    "traffic": "yellow",
                    "workOrderIds": [],
                },
            )
            edges.append({"from": oid, "to": fid, "type": "decompose", "baseline": False})
            for sr in ft.get("srs") or []:
                sid = sr.get("srId")
                if not sid:
                    continue
                nodes.setdefault(
                    sid,
                    {
                        "id": sid,
                        "layer": "sr",
                        "title": sr.get("title"),
                        "baseline": False,
                        "traffic": "yellow",
                        "workOrderIds": [],
                    },
                )
                edges.append({"from": fid, "to": sid, "type": "decompose", "baseline": False})
                dwo = sr.get("designWo")
                if dwo:
                    edges.append({"from": dwo, "to": sid, "type": "deliveredBy", "baseline": False})


def build_req_graph(project_id: str) -> dict:
    """业务视角需求图：OR/FT/SR/AR 节点 + 分解/映射/交付边。"""
    proj = load_project(project_id)
    wo_by_id = _wo_map(project_id)
    nodes: dict[str, dict] = {}
    edges: list[dict] = []

    graph = proj.get("ipdGraph") or {}
    root = {
        "layer": "or",
        "id": graph.get("orId"),
        "title": graph.get("title"),
        "mapsToOr": graph.get("mapsToOr"),
        "workOrderIds": graph.get("workOrderIds") or [],
        "children": graph.get("children") or [],
    }
    _walk_ipd_node(root, parent_id=None, parent_layer=None, wo_by_id=wo_by_id, nodes=nodes, edges=edges, baseline=True)

    draft_ref = (proj.get("tr2Draft") or {}).get("ref")
    if draft_ref:
        dpath = VC / draft_ref
        if dpath.is_file():
            try:
                _walk_tr2_draft(_load_json(dpath), nodes, edges)
            except json.JSONDecodeError:
                pass

    # 去重边
    seen: set[tuple] = set()
    uniq_edges: list[dict] = []
    for e in edges:
        key = (e["from"], e["to"], e["type"])
        if key in seen:
            continue
        seen.add(key)
        uniq_edges.append(e)

    by_layer: dict[str, list[str]] = {}
    for n in nodes.values():
        by_layer.setdefault(n["layer"], []).append(n["id"])

    return {
        "schemaVersion": "req-graph-v1",
        "projectId": project_id,
        "nodes": sorted(nodes.values(), key=lambda x: (_LAYER_ORDER.index(x["layer"]) if x["layer"] in _LAYER_ORDER else 9, x["id"])),
        "edges": uniq_edges,
        "counts": {layer: len(ids) for layer, ids in by_layer.items()},
        "baselineNodeCount": sum(1 for n in nodes.values() if n.get("baseline")),
        "draftNodeCount": sum(1 for n in nodes.values() if not n.get("baseline")),
    }


def parse_dag_converge_query(qs: dict[str, list[str]] | None) -> dict:
    """看板 DAG 收敛参数。默认 lens=focus（只展开非绿灯 + 1 跳邻居）。"""
    qs = qs or {}
    lens = (qs.get("lens") or ["focus"])[0].strip() or "focus"
    phase = (qs.get("phase") or [""])[0].strip() or None
    traffic_raw = (qs.get("traffic") or [""])[0]
    kind_raw = (qs.get("kind") or [""])[0]
    layer_raw = (qs.get("layer") or [""])[0]
    hops = (qs.get("hops") or ["1"])[0]
    try:
        neighbor_hops = max(0, min(3, int(hops)))
    except ValueError:
        neighbor_hops = 1

    def _split_csv(raw: str) -> list[str] | None:
        items = [x.strip() for x in (raw or "").split(",") if x.strip()]
        return items or None

    return {
        "lens": lens,
        "phase": phase,
        "traffic": _split_csv(traffic_raw),
        "kind": _split_csv(kind_raw),
        "layer": _split_csv(layer_raw),
        "neighborHops": neighbor_hops,
    }


def _wo_phase_index(spine: list[dict]) -> dict[str, set[str]]:
    idx: dict[str, set[str]] = {}
    for step in spine:
        ph = step.get("phaseId") or ""
        for wid in step.get("workOrderIds") or []:
            idx.setdefault(wid, set()).add(ph)
    return idx


def _expand_neighbors(seed: set[str], edges: list[dict], hops: int, *, edge_types: set[str] | None = None) -> set[str]:
    if hops <= 0:
        return set(seed)
    out = set(seed)
    for _ in range(hops):
        nxt: set[str] = set()
        for e in edges:
            if edge_types and e.get("type") not in edge_types:
                continue
            if e["from"] in out and e["to"] not in out:
                nxt.add(e["to"])
            if e["to"] in out and e["from"] not in out:
                nxt.add(e["from"])
        if not nxt:
            break
        out |= nxt
    return out


def converge_mgmt_dag(mgmt: dict, converge: dict, wo_by_id: dict[str, dict] | None = None) -> tuple[dict, dict]:
    """按维度收敛管理 DAG；返回 (子图, rollup 统计)。"""
    lens = converge.get("lens") or "focus"
    if lens == "full":
        return mgmt, {"hidden": 0, "lens": "full"}

    nodes = {n["id"]: n for n in mgmt.get("nodes") or []}
    edges = mgmt.get("edges") or []
    wo_by_id = wo_by_id or nodes
    phase_idx = _wo_phase_index(mgmt.get("workflowSpine") or [])

    traffic_allow = set(converge.get("traffic") or ["red", "yellow"])
    kind_allow = set(converge["kind"]) if converge.get("kind") else None
    phase = converge.get("phase")
    hops = int(converge.get("neighborHops") or 1)

    seed: set[str] = set()
    for nid, n in nodes.items():
        if phase and phase not in phase_idx.get(nid, set()):
            continue
        if kind_allow and n.get("kind") not in kind_allow:
            continue
        if n.get("traffic") in traffic_allow:
            seed.add(nid)
        if n.get("ready"):
            seed.add(nid)

    for e in edges:
        if e.get("status") in ("open", "waiting"):
            seed.add(e["from"])
            seed.add(e["to"])

    if phase and not seed:
        for nid, phases in phase_idx.items():
            if phase in phases:
                seed.add(nid)

    selected = _expand_neighbors(seed, edges, hops, edge_types={"dependsOn"})

    sub_nodes = [nodes[i] for i in sorted(selected) if i in nodes]
    sub_edges = [
        e
        for e in edges
        if e["from"] in selected and e["to"] in selected and e.get("status") != "satisfied"
    ]
    if lens == "focus":
        sub_edges = [e for e in sub_edges if e.get("status") in ("open", "waiting")] or [
            e for e in edges if e["from"] in selected and e["to"] in selected and e.get("status") != "satisfied"
        ][:20]

    hidden = len(nodes) - len(sub_nodes)
    by_kind: dict[str, int] = {}
    for nid, n in nodes.items():
        if nid in selected:
            continue
        k = n.get("kindLabel") or n.get("kind") or "?"
        by_kind[k] = by_kind.get(k, 0) + 1

    ready = [n["id"] for n in sub_nodes if n.get("ready")]
    out = {
        **mgmt,
        "nodes": sub_nodes,
        "edges": sub_edges,
        "readyNodeIds": ready,
        "openEdgeCount": sum(1 for e in sub_edges if e.get("status") != "satisfied"),
    }
    rollup = {
        "lens": lens,
        "hiddenNodes": hidden,
        "hiddenByKind": by_kind,
        "shownNodes": len(sub_nodes),
        "shownEdges": len(sub_edges),
        "phase": phase,
    }
    return out, rollup


def converge_req_graph(req: dict, converge: dict, wo_by_id: dict[str, dict]) -> tuple[dict, dict]:
    """收敛业务需求图：默认只保留非绿子图 + 分解祖先链 + 相关跨链。"""
    lens = converge.get("lens") or "focus"
    if lens == "full":
        return req, {"hidden": 0, "lens": "full"}

    nodes = {n["id"]: n for n in req.get("nodes") or []}
    edges = req.get("edges") or []
    layer_allow = set(converge["layer"]) if converge.get("layer") else None
    hops = 0 if lens == "issues" else 1

    seed: set[str] = set()
    for nid, n in nodes.items():
        if layer_allow and n.get("layer") not in layer_allow:
            continue
        if lens == "issues":
            continue
        if not n.get("baseline") and lens == "focus":
            if n.get("traffic") == "green":
                continue
        if n.get("traffic") in ("red", "yellow"):
            seed.add(nid)

    for e in edges:
        if e.get("type") != "deliveredBy":
            continue
        w = wo_by_id.get(e["from"])
        if w and w.get("traffic") in ("red", "yellow"):
            seed.add(e["to"])
            seed.add(e["from"])

    if lens == "issues":
        for wid, w in wo_by_id.items():
            if w.get("kind") == "issue" and w.get("traffic") in ("red", "yellow"):
                seed.add(wid)
        for e in edges:
            if e.get("type") == "deliveredBy" and e["from"] in seed:
                seed.add(e["to"])

    decompose = [e for e in edges if e.get("type") == "decompose"]
    changed = True
    while changed:
        changed = False
        for e in decompose:
            if e["to"] in seed and e["from"] not in seed:
                seed.add(e["from"])
                changed = True

    if hops > 0:
        seed = _expand_neighbors(seed, edges, hops)

    for e in edges:
        if e.get("type") == "mapsTo" and (e["from"] in seed or e["to"] in seed):
            seed.add(e["from"])
            seed.add(e["to"])

    selected = set(seed)
    sub_nodes = [nodes[i] for i in sorted(selected) if i in nodes]
    sub_edges = [e for e in edges if e["from"] in selected and e["to"] in selected]

    hidden_by_layer: dict[str, int] = {}
    for nid, n in nodes.items():
        if nid in selected:
            continue
        layer = n.get("layer") or "?"
        hidden_by_layer[layer] = hidden_by_layer.get(layer, 0) + 1

    out = {**req, "nodes": sub_nodes, "edges": sub_edges}
    rollup = {
        "lens": lens,
        "hiddenNodes": len(nodes) - len(sub_nodes),
        "hiddenByLayer": hidden_by_layer,
        "shownNodes": len(sub_nodes),
        "shownEdges": len(sub_edges),
    }
    return out, rollup


def project_dag_view(project_id: str, converge: dict | None = None) -> dict:
    converge = converge or {"lens": "focus"}
    full_mgmt = build_mgmt_dag(project_id)
    full_req = build_req_graph(project_id)
    wo_by_id = {n["id"]: n for n in full_mgmt["nodes"]}

    mgmt, mgmt_rollup = converge_mgmt_dag(full_mgmt, converge, wo_by_id)
    req, req_rollup = converge_req_graph(full_req, converge, wo_by_id)

    spine = mgmt.get("workflowSpine") or full_mgmt.get("workflowSpine") or []
    if converge.get("phase"):
        ph = converge["phase"]
        spine = [s for s in spine if s.get("phaseId") == ph]
        mgmt = {**mgmt, "workflowSpine": spine}

    full_summary = {
        "mgmtNodeCount": len(full_mgmt["nodes"]),
        "mgmtEdgeCount": len(full_mgmt["edges"]),
        "reqNodeCount": len(full_req["nodes"]),
        "reqEdgeCount": len(full_req["edges"]),
    }
    return {
        "projectId": project_id,
        "title": load_project(project_id).get("title"),
        "graphModel": "DAG",
        "converge": converge,
        "rollup": {"mgmt": mgmt_rollup, "req": req_rollup},
        "mgmt": mgmt,
        "req": req,
        "full": full_summary,
        "summary": {
            "mgmtNodeCount": len(mgmt["nodes"]),
            "mgmtEdgeCount": len(mgmt["edges"]),
            "openDepends": mgmt["openEdgeCount"],
            "readyWorkOrders": len(mgmt.get("readyNodeIds") or []),
            "reqNodeCount": len(req["nodes"]),
            "reqEdgeCount": len(req["edges"]),
            "hasCycle": full_mgmt["hasCycle"],
            "fullMgmtNodeCount": full_summary["mgmtNodeCount"],
            "fullReqNodeCount": full_summary["reqNodeCount"],
            "hiddenMgmtNodes": mgmt_rollup.get("hiddenNodes", 0),
            "hiddenReqNodes": req_rollup.get("hiddenNodes", 0),
        },
    }
