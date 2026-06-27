#!/usr/bin/env python3
"""VP / PM 调度器输入 — 项目健康 + 团队通道 + 成本，供资源编排决策。

真源输出：data/scheduling-input.json
消费方：scheduler_lib 唤醒 prompt、pm_openclaw_wake、ag_dispatch、看板 API。
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

VC = Path("/home/cx/vcompany")
OUT_PATH = VC / "data" / "scheduling-input.json"
TEAM_HEALTH = VC / "data" / "team-channel-health.json"
TEAM_MEMBERS = VC / "data" / "team-members.json"
COST_SUMMARY = VC / "data" / "ag-cost-summary.json"
COST_CONFIG = VC / "data" / "ag-cost-config.json"
ISSUE_CONFIG = VC / "data" / "issue-dispatch-config.json"
APPROVAL_POLICY = VC / "data" / "work-order-approval-policy.json"
IPD_WORKFLOW = VC / "data" / "workflows" / "ipd-tr-workflow-v1.json"
PROJECTS = VC / "data" / "projects"

_SCRIPTS = VC / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

_TRAFFIC_RANK = {"red": 0, "yellow": 1, "green": 2}
_DIM_RANK = {"quality": 0, "dependency": 1, "cost": 2, "gate": 3, "progress": 4, "scope": 5}
_SEV_RANK = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}


def _now() -> str:
    return datetime.now().astimezone().isoformat()


def _load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _check_by_id(health: dict, check_id: str) -> dict:
    for c in health.get("checks") or []:
        if c.get("id") == check_id:
            return c
    return {}


def load_team_health() -> dict:
    return _load_json(TEAM_HEALTH)


def load_cost_context() -> dict:
    summary = _load_json(COST_SUMMARY)
    config = _load_json(COST_CONFIG)
    caps = config.get("caps") or {}
    team_cap = float(caps.get("teamCapCny") or caps.get("tb001CapCny") or 50)
    week_cny = float(summary.get("weekLingyaCny") or 0)
    ratio = week_cny / team_cap if team_cap else 0
    if ratio >= 1:
        traffic, dim = "red", "cost"
    elif ratio >= 0.8:
        traffic, dim = "yellow", "cost"
    else:
        traffic, dim = "green", "cost"
    return {
        "traffic": traffic,
        "dim": dim,
        "weekLingyaCny": week_cny,
        "teamCapCny": team_cap,
        "utilization": round(ratio, 3),
        "today": summary.get("today"),
        "syncedAt": summary.get("syncedAt"),
    }


def _bridge_backlog_by_member(health: dict, issue_cfg: dict) -> dict[str, int]:
    check = _check_by_id(health, "bridge_backlog")
    detail = check.get("detail") or {}
    if not isinstance(detail, dict):
        return {}
    out: dict[str, int] = {}
    for member_id, rel in (issue_cfg.get("bridge_members") or {}).items():
        key = Path(str(rel)).name
        out[member_id] = int(detail.get(key) or 0)
    return out


def build_member_capacity(health: dict, issue_cfg: dict) -> list[dict]:
    from ag_dispatch import resolve_route  # noqa: E402
    from scheduler_lib import active_scheduler  # noqa: E402

    backlog = _bridge_backlog_by_member(health, issue_cfg)
    sch = active_scheduler()
    gw = _check_by_id(health, "openclaw_gateway")
    spawn = _check_by_id(health, "po_spawn_path")
    router = _check_by_id(health, "bridge_router")
    openclaw_ok = bool(gw.get("ok")) and bool(spawn.get("ok"))
    bridge_ok = bool(router.get("ok"))

    rows: list[dict] = []
    for m in _load_json(TEAM_MEMBERS).get("members") or []:
        if m.get("memberType") != "ag" or m.get("status") != "active":
            continue
        mid = m["memberId"]
        route = resolve_route(mid, issue_cfg)
        proc = backlog.get(mid, 0)
        reasons: list[str] = []
        available = True
        if route == "bridge":
            if not bridge_ok:
                available = False
                reasons.append("桥路由器未就绪")
            if proc >= 5:
                available = False
                reasons.append(f"bridge 积压 {proc}")
        elif route == "openclaw":
            if not openclaw_ok:
                available = False
                reasons.append("OpenClaw gateway/spawn 未就绪")
        if mid == sch["memberId"] and not _check_by_id(health, "scheduler").get("ok"):
            reasons.append("调度器岗近期 spawn_fail")

        rows.append(
            {
                "memberId": mid,
                "displayName": m.get("displayName"),
                "orgRole": m.get("orgRole"),
                "channel": m.get("channel"),
                "route": route,
                "bridgeBacklog": proc,
                "schedulerCapable": bool(m.get("schedulerCapable")),
                "isActiveScheduler": mid == sch["memberId"],
                "available": available,
                "unavailableReasons": reasons,
            }
        )
    return rows


def _priority_score(wo: dict) -> int:
    traffic = wo.get("traffic", "yellow")
    base = {0: 300, 1: 200, 2: 0}.get(_TRAFFIC_RANK.get(traffic, 1), 100)
    sev = (wo.get("severity") or "P3").upper()
    base += {0: 80, 1: 50, 2: 20, 3: 5}.get(_SEV_RANK.get(sev, 9), 0)
    dim = (wo.get("trafficCause") or {}).get("dim") or "progress"
    base += 30 - _DIM_RANK.get(dim, 4) * 3
    if wo.get("kind") == "issue":
        base += 10
    return base


def build_work_queue(wos: list[dict], issue_cfg: dict) -> list[dict]:
    from issue_flow import match_rule  # noqa: E402
    from scheduler_lib import active_scheduler  # noqa: E402

    issues_dir = VC / (issue_cfg.get("issues_dir") or "data/issues")
    queue: list[dict] = []
    sch_id = active_scheduler()["memberId"]

    for w in wos:
        if w.get("traffic") == "green":
            continue
        tc = w.get("trafficCause") or {}
        item: dict[str, Any] = {
            "id": w["id"],
            "kind": w.get("kind"),
            "kindLabel": w.get("kindLabel"),
            "title": w.get("title"),
            "traffic": w["traffic"],
            "status": w.get("status"),
            "primaryDim": tc.get("dim"),
            "primaryDimLabel": tc.get("label"),
            "detail": tc.get("detail"),
            "dims": w.get("trafficDims") or [],
            "owner": (w.get("owner") or {}).get("memberId"),
            "dependsOn": w.get("dependsOn") or [],
        }
        if w.get("kind") == "issue":
            fp = issues_dir / f"{w['id']}.json"
            issue = _load_json(fp) if fp.is_file() else w
            rule = match_rule(issue, issue_cfg)
            item["suggestedAssignee"] = rule.get("assignee")
            item["suggestedMethod"] = rule.get("method")
            item["suggestedTaskType"] = rule.get("task_type")
        elif w.get("kind") == "dev":
            item["suggestedAssignee"] = item["owner"] or sch_id
            item["suggestedMethod"] = "scheduler"
        elif w.get("kind") == "mgmt":
            item["suggestedAssignee"] = sch_id
            item["suggestedMethod"] = "scheduler"
        else:
            item["suggestedAssignee"] = item["owner"] or sch_id
            item["suggestedMethod"] = "bridge" if item["owner"] and item["owner"].startswith("ag-") else "scheduler"
        item["priority"] = _priority_score(w)
        queue.append(item)
    queue.sort(key=lambda x: (-x["priority"], x["id"]))
    return queue


def load_approval_policy() -> dict:
    return _load_json(APPROVAL_POLICY)


def load_ipd_workflow() -> dict:
    return _load_json(IPD_WORKFLOW)


def _needs_dual_approval(wo: dict, policy: dict) -> tuple[bool, str | None]:
    """粗判：管理/成本/看板类工单或显式标签须 VP+总裁。"""
    tags = wo.get("approvalTags") or []
    if tags:
        dual = {c["id"] for c in (policy.get("dualApprovalRequired") or {}).get("categories") or []}
        hit = [t for t in tags if t in dual]
        if hit:
            return True, hit[0]
    kind = wo.get("kind")
    title = (wo.get("title") or "").lower()
    if kind == "mgmt" and any(k in title for k in ("成本", "cap", "预算", "tr1", "submit")):
        if "submit" in title or "成本" in title or "cap" in title:
            return True, "cost" if "成本" in title or "cap" in title else "company_process"
    links = wo.get("links") or {}
    if links.get("dashboardChange"):
        return True, "dashboard_change"
    return False, None


def build_constraints(health: dict, cost: dict, members: list[dict]) -> dict:
    gw = _check_by_id(health, "openclaw_gateway")
    spawn = _check_by_id(health, "po_spawn_path")
    router = _check_by_id(health, "bridge_router")
    sched = _check_by_id(health, "scheduler")
    return {
        "readyForFlow": bool(health.get("readyForFlow")),
        "teamOk": bool(health.get("ok")),
        "p0Failed": health.get("p0") or [],
        "failedChecks": health.get("failed") or [],
        "openclawSpawnOk": bool(gw.get("ok")) and bool(spawn.get("ok")),
        "bridgeRouterOk": bool(router.get("ok")),
        "schedulerOk": bool(sched.get("ok")),
        "costTraffic": cost.get("traffic"),
        "costUtilization": cost.get("utilization"),
        "preferLowCostRoute": cost.get("traffic") != "green",
        "availableMembers": [m["memberId"] for m in members if m.get("available")],
    }


def build_recommendations(
    *,
    project: dict,
    queue: list[dict],
    constraints: dict,
    members: list[dict],
    policy: dict | None = None,
    wos_by_id: dict[str, dict] | None = None,
) -> list[dict]:
    policy = policy or load_approval_policy()
    wos_by_id = wos_by_id or {}
    recs: list[dict] = []
    prio = 0

    if not constraints.get("readyForFlow"):
        for cid in constraints.get("p0Failed") or []:
            recs.append(
                {
                    "priority": prio,
                    "dim": "dependency",
                    "action": f"先修复团队 P0 通道：{cid}",
                    "assignee": None,
                    "method": "human",
                    "reason": "readyForFlow=false，暂停新业务 spawn",
                }
            )
            prio += 1

    if constraints.get("costTraffic") == "red":
        recs.append(
            {
                "priority": prio,
                "dim": "cost",
                "action": "成本触顶：优先 bridge/订阅通道，避免灵芽 metered deep",
                "assignee": None,
                "method": "policy",
                "reason": f"周灵芽 ¥{project.get('cost', {}).get('weekLingyaCny')} / cap",
            }
        )
        prio += 1

    member_avail = {m["memberId"]: m for m in members}
    dual_roles = (policy.get("dualApprovalRequired") or {}).get("roles") or ["human-vp", "human-ceo"]
    for item in queue[:10]:
        wo = wos_by_id.get(item["id"], {})
        need_dual, dual_cat = _needs_dual_approval(wo, policy)
        if need_dual:
            recs.append(
                {
                    "priority": prio,
                    "dim": dual_cat or "gate",
                    "dimLabel": "双批",
                    "action": f"待 VP+总裁审批：{item['id']}",
                    "workOrderId": item["id"],
                    "kind": item.get("kind"),
                    "traffic": item.get("traffic"),
                    "assignee": dual_roles,
                    "method": "vp_ceo_dual",
                    "reason": item.get("detail"),
                    "approvalCategory": dual_cat,
                }
            )
            prio += 1
            continue
        assignee = item.get("suggestedAssignee")
        mrow = member_avail.get(assignee or "")
        if mrow and not mrow.get("available"):
            assignee = None
            fallback_reason = "建议责任人通道不可用"
        else:
            fallback_reason = None
        recs.append(
            {
                "priority": prio,
                "dim": item.get("primaryDim") or "progress",
                "dimLabel": item.get("primaryDimLabel"),
                "action": f"推进 {item['id']}",
                "workOrderId": item["id"],
                "kind": item.get("kind"),
                "traffic": item.get("traffic"),
                "assignee": assignee,
                "method": item.get("suggestedMethod"),
                "reason": item.get("detail"),
                "fallbackNote": fallback_reason,
                "approval": "self",
            }
        )
        prio += 1

    primary = (project.get("primaryDims") or [])[:2]
    for dim_row in primary:
        if any(r.get("dim") == dim_row.get("dim") for r in recs):
            continue
        recs.append(
            {
                "priority": prio,
                "dim": dim_row.get("dim"),
                "dimLabel": dim_row.get("label"),
                "action": f"收敛项目主因·{dim_row.get('label')}",
                "assignee": None,
                "method": "vp_review",
                "reason": f"红{dim_row.get('red', 0)}/黄{dim_row.get('yellow', 0)}",
            }
        )
        prio += 1
    return recs


def format_scheduling_brief(snapshot: dict, *, max_items: int = 8) -> str:
    """机读快照 → 调度器/VP prompt 附加上下文（短）。"""
    proj = snapshot.get("project") or {}
    team = snapshot.get("team") or {}
    cost = snapshot.get("cost") or {}
    constraints = snapshot.get("constraints") or {}
    lines = [
        "【调度输入·项目+团队+成本】",
        f"项目 {proj.get('traffic', '?')} · 主因 "
        + " / ".join(
            f"{d.get('label')}({d.get('red', 0)}红{d.get('yellow', 0)}黄)"
            for d in (proj.get("primaryDims") or [])[:2]
        ),
        f"团队 readyForFlow={constraints.get('readyForFlow')} failed={','.join(constraints.get('failedChecks') or []) or '—'}",
        f"成本 周灵芽¥{cost.get('weekLingyaCny', '?')}/{cost.get('teamCapCny', '?')} ({cost.get('traffic')})",
    ]
    bundles = snapshot.get("compiledBundles") or {}
    bstats = bundles.get("stats") or {}
    if bstats.get("bundleCount"):
        lines.append(
            f"节点编译 bundles={bstats.get('bundleCount')} 合并={bstats.get('mergedTasks')} "
            f"省spawn≈{bstats.get('estimatedSpawnSave')} token≈{bstats.get('estimatedTokenSave')}"
        )
    for r in (snapshot.get("recommendations") or [])[:max_items]:
        who = r.get("assignee") or "—"
        lines.append(
            f"- P{r['priority']} [{r.get('dimLabel') or r.get('dim')}] {r.get('action')} → {who} ({r.get('method')})"
        )
    return "\n".join(lines)


def build_scheduling_input(project_id: str = "vcompany-v1") -> dict:
    from scheduler_lib import active_scheduler  # noqa: E402
    from work_order_lib import list_work_orders, project_health_overview  # noqa: E402

    issue_cfg = _load_json(ISSUE_CONFIG)
    health = load_team_health()
    cost = load_cost_context()
    overview = project_health_overview(project_id)
    wos = list_work_orders(project_id)
    members = build_member_capacity(health, issue_cfg)
    queue = build_work_queue(wos, issue_cfg)
    constraints = build_constraints(health, cost, members)
    project = {
        "projectId": project_id,
        "title": overview.get("title"),
        "traffic": overview.get("traffic"),
        "riskScore": overview.get("riskScore"),
        "primaryDims": overview.get("primaryDims"),
        "dimSummary": overview.get("dimSummary"),
        "weakestLink": overview.get("weakestLink"),
        "headlines": overview.get("headlines"),
        "openIssueCount": len([w for w in wos if w.get("kind") == "issue" and w.get("traffic") != "green"]),
    }
    team = {
        "ok": health.get("ok"),
        "readyForFlow": health.get("readyForFlow"),
        "failed": health.get("failed"),
        "p0": health.get("p0"),
        "activeScheduler": active_scheduler(),
        "members": members,
    }
    policy = load_approval_policy()
    wos_by_id = {w["id"]: w for w in wos}
    recommendations = build_recommendations(
        project={**project, "cost": cost},
        queue=queue,
        constraints=constraints,
        members=members,
        policy=policy,
        wos_by_id=wos_by_id,
    )
    try:
        from dag_compile_lib import compile_execution_dag  # noqa: E402

        compiled = compile_execution_dag(project_id)
    except Exception:
        compiled = None
    try:
        from node_compile_lib import compile_node_bundles  # noqa: E402

        bundles = compile_node_bundles(project_id)
    except Exception:
        bundles = None
    if bundles and bundles.get("bundles"):
        bundle_recs = []
        for i, b in enumerate(bundles["bundles"][:3]):
            bundle_recs.append(
                {
                    "priority": 50 + i,
                    "dim": "progress",
                    "dimLabel": "节点编译",
                    "action": f"合并投递 {b['bundleId']}（{b['taskCount']} 项）",
                    "workOrderId": b["workOrderIds"][0] if b.get("workOrderIds") else None,
                    "assignee": b.get("assignee"),
                    "method": b.get("method"),
                    "reason": f"省 spawn≈{b.get('estimatedSpawnSave', 0)} · token≈{b.get('estimatedTokenSave', 0)}",
                    "bundleId": b.get("bundleId"),
                    "bundleWorkOrders": b.get("workOrderIds"),
                }
            )
        recommendations = bundle_recs + recommendations
    return {
        "version": 1,
        "ts": _now(),
        "audience": ["vp", "pm_scheduler", "ag_dispatch"],
        "projectId": project_id,
        "project": project,
        "team": team,
        "cost": cost,
        "constraints": constraints,
        "approvalPolicy": {
            "ref": str(APPROVAL_POLICY.relative_to(VC)),
            "dualApprovalCategories": [
                c.get("label") for c in (policy.get("dualApprovalRequired") or {}).get("categories") or []
            ],
            "selfResolve": (policy.get("selfResolve") or {}).get("label"),
        },
        "workflow": {
            "ref": str(IPD_WORKFLOW.relative_to(VC)),
            "workflowId": load_ipd_workflow().get("workflowId"),
            "phases": [p.get("phaseId") for p in load_ipd_workflow().get("phases") or []],
        },
        "workQueue": queue,
        "compiledExecution": compiled,
        "compiledBundles": bundles,
        "compileAuthority": {
            "spawn": "interpreter",
            "mergeHint": "compiledBundles",
            "waveHint": "compiledExecution",
            "note": "spawn 真源=workQueue；节点合并看 compiledBundles；波次仅 VP 简报",
        },
        "recommendations": recommendations,
        "brief": format_scheduling_brief(
            {
                "project": project,
                "team": team,
                "cost": cost,
                "constraints": constraints,
                "recommendations": recommendations,
            }
        ),
        "sources": {
            "teamHealth": str(TEAM_HEALTH.relative_to(VC)),
            "projectOverview": f"/api/projects/{project_id}/overview",
            "workOrders": f"/api/work-orders?project={project_id}",
            "schedulerConfig": "data/scheduler-config.json",
            "issueDispatch": "data/issue-dispatch-config.json",
        },
    }


def refresh_scheduling_input(project_id: str = "vcompany-v1") -> dict:
    snap = build_scheduling_input(project_id)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(snap, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return snap


def load_scheduling_input() -> dict:
    if OUT_PATH.is_file():
        return _load_json(OUT_PATH)
    return refresh_scheduling_input()
