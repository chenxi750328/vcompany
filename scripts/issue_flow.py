#!/usr/bin/env python3
"""问题单 MVP — 0-token outbox 扫描 → 登记 → 分派。

分派唯一入口：ag_dispatch.dispatch_task（bridge / openclaw 路由在门面内，本模块不见队列/wake/HTTP 细节）。

由 vp-bridge-router 周期性调用 tick()；也可 CLI：python3 scripts/issue_flow.py [--once]
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
CONFIG_PATH = VC / "data" / "issue-dispatch-config.json"
STATE_PATH = VC / "data" / ".issue-flow.state.json"
TOOLS = VC / "tools" / "chenfangzhu"

if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


def _now() -> str:
    return datetime.now().astimezone().isoformat()


def load_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def save_json_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def load_config() -> dict:
    return load_json(CONFIG_PATH) or {}


def load_state() -> dict:
    return load_json(STATE_PATH) or {"processed_outbox": {}, "tick_count": 0}


def save_state(st: dict) -> None:
    save_json_atomic(STATE_PATH, st)


def log(msg: str) -> None:
    ts = datetime.now().astimezone().strftime("%H:%M:%S")
    print(f"[{ts}] [issue-flow] {msg}", flush=True)


def is_issue_ticket(path: Path, data: dict) -> bool:
    name = path.stem.lower()
    if name.startswith("issue-fix-"):
        return False
    if data.get("kind") == "issue_ticket":
        return True
    upper = path.name.upper()
    return upper.startswith("ISSUE-") and upper.endswith(".JSON")


def outbox_key(path: Path) -> str:
    try:
        st = path.stat()
        return f"{path.resolve()}:{int(st.st_mtime)}:{st.st_size}"
    except OSError:
        return str(path.resolve())


def issue_registry_path(issue_id: str, cfg: dict) -> Path:
    rel = cfg.get("issues_dir", "data/issues")
    base = Path(rel) if str(rel).startswith("/") else VC / rel
    return base / f"{issue_id}.json"


def already_registered(issue_id: str, cfg: dict) -> dict | None:
    p = issue_registry_path(issue_id, cfg)
    return load_json(p)


def _resolve_rule_assignee(rule: dict) -> dict:
    if str(VC / "scripts") not in sys.path:
        sys.path.insert(0, str(VC / "scripts"))
    from scheduler_lib import active_scheduler, is_scheduler_ref, resolve_assignee_ref  # noqa: E402

    out = dict(rule)
    assignee = out.get("assignee", "")
    if is_scheduler_ref(str(assignee)):
        sch = active_scheduler()
        out["assignee"] = sch["memberId"]
        out["openclawAgentId"] = sch["openclawAgentId"]
        out["schedulerDisplayName"] = sch["displayName"]
        out["pattern"] = out.get("pattern", "scheduler")
    elif assignee:
        out["assignee"] = resolve_assignee_ref(str(assignee))
    if is_scheduler_ref(str(out.get("openclawAgentId", ""))):
        out["openclawAgentId"] = active_scheduler()["openclawAgentId"]
    return out


def match_rule(issue: dict, cfg: dict) -> dict:
    """分派优先级：assignee_hint > type_rules > component_rules > default。"""
    hint = (issue.get("assignee_hint") or "").strip()
    if hint:
        bridge_members = cfg.get("bridge_members") or {}
        if hint in bridge_members:
            return {
                "assignee": hint,
                "method": "bridge",
                "task_type": issue.get("task_type") or issue.get("taskType") or "routine",
                "pattern": "assignee_hint",
            }
        return {
            "assignee": hint,
            "method": "scheduler",
            "openclawAgentId": "main",
            "pattern": "assignee_hint",
        }

    issue_type = (issue.get("issueType") or issue.get("type") or "").strip().lower()
    if issue_type:
        for rule in cfg.get("type_rules", []):
            types = rule.get("issueTypes") or rule.get("issueType")
            if isinstance(types, str):
                types = [types]
            if types and issue_type in [str(t).lower() for t in types]:
                return _resolve_rule_assignee(rule)

    component = issue.get("component") or ""
    title = issue.get("title") or ""
    text = f"{component} {title}".lower()
    for rule in cfg.get("component_rules", []):
        pat = rule.get("pattern", "")
        if pat and re.search(pat, text, re.IGNORECASE):
            return _resolve_rule_assignee(rule)
    raw = cfg.get("default_assignee") or {
        "assignee": cfg.get("schedulerRef", "@scheduler"),
        "method": "scheduler",
        "openclawAgentId": cfg.get("schedulerRef", "@scheduler"),
    }
    return _resolve_rule_assignee(raw)


def is_scheduler_method(method: str) -> bool:
    return (method or "").strip().lower() in ("spawn", "scheduler")


def spawn_severities(cfg: dict) -> tuple[str, ...]:
    oc = cfg.get("openclaw") or {}
    raw = oc.get("spawn_severities")
    if isinstance(raw, list) and raw:
        return tuple(str(s).upper() for s in raw)
    return ("P0", "P1", "P2")


def write_vp_wake(issue: dict) -> None:
    if str(VC / "scripts") not in sys.path:
        sys.path.insert(0, str(VC / "scripts"))
    try:
        from vp_wake_store import write_wake  # noqa: E402

        write_wake(
            {
                "ts": _now(),
                "reason": "tier0_p0",
                "action": "vp_execute",
                "escalate": True,
                "issue": {"id": issue.get("id"), "title": issue.get("title"), "severity": issue.get("severity")},
                "cursor": {"consumed": False, "source": "issue_flow"},
            },
            feishu=False,
        )
    except Exception as e:
        log(f"vp wake failed: {e}")


def build_fix_prompt(issue: dict) -> str:
    ev = issue.get("evidence") or {}
    parts = [
        f"【问题单 {issue.get('id')} · {issue.get('severity', 'P?')}】{issue.get('title', '')}",
        f"组件：{issue.get('component', '—')}",
        f"发现人：{issue.get('persona', issue.get('discoveredBy', '—'))}",
    ]
    if issue.get("proposed_fix"):
        parts.append(f"建议修复：{issue['proposed_fix']}")
    if isinstance(ev, dict):
        for k, v in ev.items():
            parts.append(f"证据·{k}：{v}")
    elif ev:
        parts.append(f"证据：{ev}")
    parts.append("完成后在 outbox 回写处理结果；勿横向派给其他 AG。")
    return "\n".join(parts)


def bridge_root_for_member(member_id: str, cfg: dict) -> Path | None:
    rel = (cfg.get("bridge_members") or {}).get(member_id)
    if not rel:
        return None
    return Path(rel) if str(rel).startswith("/") else VC / rel


def recall_bridge_dispatch(issue: dict, cfg: dict) -> dict:
    """撤回错派 bridge 任务（processing/inbox → done/cancelled）。"""
    dispatch = issue.get("dispatch") or {}
    if dispatch.get("method") != "bridge":
        return {"ok": False, "error": "not_bridge_dispatch"}
    member = dispatch.get("memberId") or issue.get("assigned_to")
    root = bridge_root_for_member(member, cfg)
    if not root:
        return {"ok": False, "error": f"no_bridge_root:{member}"}
    task_id = issue.get("fix_task_id") or f"issue-fix-{issue['id'].lower()}"
    moved = []
    for folder in ("processing", "inbox"):
        src = root / folder / f"{task_id}.json"
        if not src.is_file():
            continue
        dst_dir = root / "done"
        dst_dir.mkdir(parents=True, exist_ok=True)
        data = load_json(src) or {}
        data["status"] = "cancelled"
        data["cancelledAt"] = _now()
        data["cancelledBy"] = "issue_flow:recall"
        data["cancelReason"] = issue.get("recall_reason") or "redispatch"
        dst = dst_dir / f"{task_id}.json"
        save_json_atomic(dst, data)
        src.unlink()
        moved.append(str(src.relative_to(VC)) if src.is_relative_to(VC) else str(src))
    issue.setdefault("history", []).append(
        {"ts": _now(), "action": "recall", "memberId": member, "taskId": task_id, "moved": moved}
    )
    return {"ok": bool(moved), "taskId": task_id, "moved": moved}


def redispatch_issue(issue_id: str, cfg: dict | None = None) -> dict:
    cfg = cfg or load_config()
    issue = already_registered(issue_id, cfg)
    if not issue:
        return {"ok": False, "error": "not_found"}
    if issue.get("dispatch", {}).get("method") == "bridge" and issue.get("status") not in (
        "pending_dispatch",
        "closed",
    ):
        recall_bridge_dispatch(issue, cfg)
    issue["status"] = "pending_dispatch"
    issue.pop("fix_task_id", None)
    dispatch_issue(issue, cfg)
    save_json_atomic(issue_registry_path(issue_id, cfg), issue)
    log(f"redispatch {issue_id} -> {issue.get('assigned_to')} status={issue.get('status')}")
    return {"ok": True, "issueId": issue_id, "assigned_to": issue.get("assigned_to"), "status": issue.get("status")}


def _issue_discovery_date(issue: dict) -> str:
    raw = str(issue.get("discoveredAt") or issue.get("createdAt") or "")
    return raw[:10] if len(raw) >= 10 else ""


def enforce_same_day_sla(cfg: dict) -> dict:
    """问题单当天闭环：verified 自动 closed；跨日未关单记入 backlog 并告警。"""
    sla = cfg.get("sla") or {}
    if sla.get("same_day_close") is False:
        return {"skipped": True}
    today = datetime.now().astimezone().strftime("%Y-%m-%d")
    out: dict = {"backlog": [], "auto_closed": [], "escalated": []}
    esc_path = VC / "data" / "vp-escalation-queue.jsonl"

    for issue in list_issues(cfg):
        iid = str(issue.get("id") or "")
        status = str(issue.get("status") or "")
        disc = _issue_discovery_date(issue)

        if status == "verified" and sla.get("auto_close_verified", True):
            r = close_issue(iid, note="same_day_sla: verified→closed", by="issue_flow:sla")
            if r.get("ok"):
                out["auto_closed"].append(iid)
            continue
        if status == "closed":
            continue
        if disc and disc < today:
            row = {"id": iid, "status": status, "discoveredAt": disc, "severity": issue.get("severity")}
            out["backlog"].append(row)
            if issue.get("severity") in ("P0", "P1"):
                out["escalated"].append(iid)
                with esc_path.open("a", encoding="utf-8") as f:
                    f.write(
                        json.dumps(
                            {
                                "ts": _now(),
                                "type": "issue_sla_backlog",
                                "issueId": iid,
                                "detail": f"跨日未闭环 status={status} discovered={disc}",
                            },
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
    if out["backlog"] or out["auto_closed"]:
        log(f"sla sweep backlog={len(out['backlog'])} closed={len(out['auto_closed'])}")
    return out


def close_issue(issue_id: str, *, note: str = "", by: str = "issue_flow") -> dict:
    cfg = load_config()
    issue = already_registered(issue_id, cfg)
    if not issue:
        return {"ok": False, "error": "not_found"}
    issue["status"] = "closed"
    issue["closedAt"] = _now()
    issue["closedBy"] = by
    if note:
        issue["close_note"] = note
    issue.setdefault("history", []).append({"ts": _now(), "action": "close", "by": by, "note": note})
    save_json_atomic(issue_registry_path(issue_id, cfg), issue)
    return {"ok": True, "issueId": issue_id}


def scheduler_allows_close(issue: dict, fix_row: dict) -> tuple[bool, str]:
    """scheduler 类须经 OpenClaw 调度器签收，禁止 Cursor 旁路关单。"""
    dispatch = issue.get("dispatch") or {}
    if not is_scheduler_method(str(dispatch.get("method", ""))):
        return True, "bridge_or_direct"
    delivery = dispatch.get("delivery") or dispatch.get("spawn") or {}
    if not delivery.get("ok"):
        return False, "scheduler_never_reached_openclaw"
    route = str(fix_row.get("route") or "")
    if fix_row.get("schedulerAck") is True:
        return True, "scheduler_ack"
    if route.startswith("openclaw"):
        return True, "openclaw_route"
    return False, f"non_scheduler_route:{route or 'missing'}"


def scan_fix_completions(cfg: dict) -> list[str]:
    """修复 outbox/done 完成 → 问题单 closed（spawn 类须 OpenClaw 调度器签收）。"""
    closed: list[str] = []
    blocked: list[str] = []
    issues = {i["id"]: i for i in list_issues(cfg)}
    if not issues:
        return closed

    bridge_cfg = load_json(VC / "data" / "vp-bridge-config.json") or {}
    roots: list[Path] = []
    for ch in (bridge_cfg.get("channels") or {}).values():
        rel = ch.get("bridgeRoot", "")
        roots.append(Path(rel) if str(rel).startswith("/") else VC / rel)

    for root in roots:
        for sub in ("outbox", "done"):
            d = root / sub
            if not d.is_dir():
                continue
            for fp in d.glob("issue-fix-*.json"):
                row = load_json(fp)
                if not row or row.get("status") not in ("done", "completed", "ok"):
                    continue
                src_issue = row.get("sourceIssue") or row.get("source_issue")
                if not src_issue:
                    tid = row.get("id") or fp.stem
                    if tid.startswith("issue-fix-"):
                        src_issue = tid.replace("issue-fix-", "").upper()
                        if not src_issue.startswith("ISSUE-"):
                            src_issue = "ISSUE-" + src_issue
                issue = issues.get(src_issue)
                if not issue or issue.get("status") == "closed":
                    continue
                allowed, reason = scheduler_allows_close(issue, row)
                if not allowed:
                    blocked.append(f"{issue['id']}:{reason}")
                    log(f"close blocked {issue['id']}: {reason}")
                    continue
                issue["status"] = "closed"
                issue["closedAt"] = _now()
                issue["closedBy"] = "issue_flow:fix_complete"
                issue["fix_outbox"] = str(fp.relative_to(VC)) if fp.is_relative_to(VC) else str(fp)
                issue.setdefault("history", []).append(
                    {
                        "ts": _now(),
                        "action": "fix_complete",
                        "outbox": issue["fix_outbox"],
                        "route": row.get("route"),
                    }
                )
                save_json_atomic(issue_registry_path(issue["id"], cfg), issue)
                closed.append(issue["id"])
                log(f"closed {issue['id']} from {fp.name}")
    if blocked:
        log(f"close blocked: {blocked}")
    return closed


def dispatch_issue(issue: dict, cfg: dict) -> dict:
    from ag_dispatch import dispatch_task, resolve_route  # noqa: E402
    from scheduler_lib import active_scheduler, resolve_spawn_agent, runtime_paths  # noqa: E402

    rule = match_rule(issue, cfg)
    assignee = rule.get("assignee", "ag-main")
    method = rule.get("method", "scheduler")
    sev = (issue.get("severity") or "P3").upper()

    escalate = (cfg.get("severity_escalate") or {}).get(sev)
    if escalate == "human-vp":
        write_vp_wake(issue)

    history_row = {"ts": _now(), "action": "dispatch", "assignee": assignee, "method": method, "rule": rule.get("pattern", "default")}
    prompt = build_fix_prompt(issue)
    task_id = f"issue-fix-{issue['id'].lower()}"
    route = resolve_route(assignee, cfg)

    result = dispatch_task(
        member_id=assignee,
        prompt=prompt,
        task_id=task_id,
        source=f"issue_flow:{issue['id']}",
        task_type=rule.get("task_type", "routine"),
        extra={
            "issueId": issue["id"],
            "title": issue.get("title", ""),
            "severity": sev,
            "openclawAgentId": resolve_spawn_agent(rule),
        },
        cfg=cfg,
    )

    if not result.get("ok"):
        issue["status"] = "dispatch_failed"
        issue["assigned_to"] = assignee
        issue["dispatch"] = result
        issue.setdefault("history", []).append({**history_row, "dispatch": result})
        return result

    if route == "bridge":
        artifact = result.get("artifact") or {}
        issue["status"] = "fix_in_progress"
        issue["assigned_to"] = assignee
        issue["dispatch"] = {"method": "bridge", "route": route, **artifact}
        if artifact.get("taskId"):
            issue["fix_task_id"] = artifact["taskId"]
    else:
        pending_st = runtime_paths()["pendingStatus"]
        agent_id = (result.get("artifact") or {}).get("agentId") or active_scheduler()["openclawAgentId"]
        issue["status"] = pending_st
        issue["assigned_to"] = active_scheduler()["memberId"] if assignee.startswith("@") else assignee
        issue["dispatch"] = {
            "method": "scheduler",
            "route": route,
            "agentId": agent_id,
            "taskId": task_id,
            "status": result.get("status"),
            "delivery": None,
        }

    issue.setdefault("history", []).append({**history_row, "dispatch": result})
    return issue.get("dispatch") or {}


def register_issue(raw: dict, source: Path, channel: str, cfg: dict) -> dict:
    issue_id = raw.get("id") or source.stem
    existing = already_registered(issue_id, cfg)
    if existing and existing.get("status") in ("dispatched", "fix_in_progress", "closed"):
        return existing

    issue = {
        "id": issue_id,
        "kind": "issue_ticket",
        "status": "pending_dispatch",
        "severity": raw.get("severity", "P3"),
        "title": raw.get("title", source.stem),
        "component": raw.get("component", ""),
        "issueType": raw.get("issueType") or raw.get("type"),
        "assignee_hint": raw.get("assignee_hint"),
        "task_type": raw.get("task_type") or raw.get("taskType"),
        "persona": raw.get("persona") or raw.get("discoveredBy", ""),
        "discoveredAt": raw.get("discoveredAt") or _now(),
        "evidence": raw.get("evidence"),
        "proposed_fix": raw.get("proposed_fix"),
        "source_channel": channel,
        "source_outbox": str(source.relative_to(VC)) if source.is_relative_to(VC) else str(source),
        "registeredAt": _now(),
        "history": [{"ts": _now(), "action": "register", "by": "issue_flow"}],
    }
    if existing:
        issue["history"] = (existing.get("history") or []) + issue["history"]
        for k in ("vp_action", "assigned_to", "dispatch"):
            if existing.get(k) and k not in issue:
                issue[k] = existing[k]

    save_json_atomic(issue_registry_path(issue_id, cfg), issue)
    return issue


def mark_outbox_intake(path: Path, issue_id: str) -> None:
    data = load_json(path) or {}
    data["intake_done"] = True
    data["intake_at"] = _now()
    data["intake_by"] = "issue_flow"
    save_json_atomic(path, data)


def scan_bridge_outboxes(cfg: dict, st: dict) -> list[tuple[str, Path]]:
    roots: list[tuple[str, Path]] = []
    bridge_cfg = load_json(VC / "data" / "vp-bridge-config.json") or {}
    for ch_id, ch in (bridge_cfg.get("channels") or {}).items():
        rel = ch.get("bridgeRoot", "")
        root = Path(rel) if str(rel).startswith("/") else VC / rel
        roots.append((ch_id, root))

    found: list[tuple[str, Path]] = []
    processed = st.get("processed_outbox") or {}
    for ch_id, root in roots:
        outbox = root / "outbox"
        if not outbox.is_dir():
            continue
        for fp in sorted(outbox.glob("*.json")):
            key = outbox_key(fp)
            if processed.get(str(fp.resolve())) == key:
                continue
            data = load_json(fp)
            if not data:
                continue
            if data.get("intake_done") or data.get("vp_received"):
                processed[str(fp.resolve())] = key
                continue
            if is_issue_ticket(fp, data):
                found.append((ch_id, fp))
            elif fp.stem.startswith("issue-fix-") and data.get("status") in ("done", "completed", "ok"):
                processed[str(fp.resolve())] = key
    st["processed_outbox"] = processed
    return found


def process_outbox_file(channel: str, path: Path, cfg: dict, st: dict) -> dict | None:
    data = load_json(path)
    if not data:
        return None
    issue_id = data.get("id") or path.stem

    issue = register_issue(data, path, channel, cfg)
    if issue.get("status") == "pending_dispatch":
        dispatch_issue(issue, cfg)
        save_json_atomic(issue_registry_path(issue_id, cfg), issue)

    mark_outbox_intake(path, issue_id)
    st.setdefault("processed_outbox", {})[str(path.resolve())] = outbox_key(path)
    log(f"intake {issue_id} from {channel} -> status={issue.get('status')} assignee={issue.get('assigned_to')}")
    return issue


def list_issues(cfg: dict | None = None) -> list[dict]:
    cfg = cfg or load_config()
    rel = cfg.get("issues_dir", "data/issues")
    issues_dir = VC / rel if not str(rel).startswith("/") else Path(rel)
    if not issues_dir.is_dir():
        return []
    rows = []
    for fp in sorted(issues_dir.glob("ISSUE-*.json"), reverse=True):
        row = load_json(fp)
        if row:
            rows.append(row)
    return rows


def tick(*, force: bool = False) -> dict:
    cfg = load_config()
    st = load_state()
    st["tick_count"] = int(st.get("tick_count") or 0) + 1
    every = int(cfg.get("poll_every_n_ticks") or 6)
    if not force and st["tick_count"] % every != 0:
        save_state(st)
        return {"skipped": True, "tick": st["tick_count"], "every": every}

    summary = {"tick": st["tick_count"], "intaken": [], "errors": []}
    for ch_id, fp in scan_bridge_outboxes(cfg, st):
        try:
            row = process_outbox_file(ch_id, fp, cfg, st)
            if row:
                summary["intaken"].append(row.get("id"))
        except Exception as e:
            summary["errors"].append({"file": str(fp), "error": str(e)})
            log(f"error {fp.name}: {e}")

    if str(VC / "scripts") not in sys.path:
        sys.path.insert(0, str(VC / "scripts"))
    from scheduler_lib import active_scheduler, pending_statuses  # noqa: E402

    # 补扫：registry 里仍是 pending_dispatch / pending_scheduler_spawn 的
    for issue in list_issues(cfg):
        status = issue.get("status")
        if status == "pending_dispatch":
            try:
                dispatch_issue(issue, cfg)
                save_json_atomic(issue_registry_path(issue["id"], cfg), issue)
                summary["intaken"].append(issue["id"] + ":redispatch")
            except Exception as e:
                summary["errors"].append({"id": issue["id"], "error": str(e)})
        elif status in pending_statuses():
            summary.setdefault("pending_scheduler", []).append(issue["id"])

    try:
        from ag_dispatch import tick as ag_dispatch_tick  # noqa: E402

        drain = ag_dispatch_tick()
        summary["ag_dispatch_drain"] = drain
        for row in drain.get("delivered") or []:
            if row.get("ok"):
                summary["intaken"].append(str(row.get("issueId")) + ":delivered")
    except Exception as e:
        summary["errors"].append({"ag_dispatch": "tick", "error": str(e)})

    completed = scan_fix_completions(cfg)
    if completed:
        summary["closed"] = completed

    sla = enforce_same_day_sla(cfg)
    if sla.get("auto_closed"):
        summary.setdefault("closed", [])
        summary["closed"].extend(sla["auto_closed"])
    if sla.get("backlog"):
        summary["issue_sla_backlog"] = sla["backlog"]
    if sla.get("escalated"):
        summary["issue_sla_escalated"] = sla["escalated"]

    st["last_tick"] = _now()
    st["last_summary"] = summary
    save_state(st)
    if summary["intaken"] or completed:
        log(f"tick done: intaken={summary['intaken']} closed={completed}")
    return summary


def main(argv: list[str]) -> int:
    if "--list" in argv:
        print(json.dumps(list_issues(), ensure_ascii=False, indent=2))
        return 0
    if "--redispatch" in argv:
        i = argv.index("--redispatch")
        if i + 1 >= len(argv):
            print("用法: issue_flow.py --redispatch ISSUE-...", file=sys.stderr)
            return 2
        print(json.dumps(redispatch_issue(argv[i + 1]), ensure_ascii=False, indent=2))
        return 0
    if "--recall" in argv:
        i = argv.index("--recall")
        if i + 1 >= len(argv):
            print("用法: issue_flow.py --recall ISSUE-...", file=sys.stderr)
            return 2
        cfg = load_config()
        issue = already_registered(argv[i + 1], cfg)
        if not issue:
            return 1
        issue["recall_reason"] = "manual_recall"
        out = recall_bridge_dispatch(issue, cfg)
        issue["status"] = "pending_dispatch"
        save_json_atomic(issue_registry_path(issue["id"], cfg), issue)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if out.get("ok") else 1
    if "--close" in argv:
        i = argv.index("--close")
        if i + 1 >= len(argv):
            print("用法: issue_flow.py --close ISSUE-... [--note text]", file=sys.stderr)
            return 2
        note = ""
        if "--note" in argv:
            j = argv.index("--note")
            if j + 1 < len(argv):
                note = argv[j + 1]
        print(json.dumps(close_issue(argv[i + 1], note=note), ensure_ascii=False, indent=2))
        return 0
    force = "--once" in argv or "--force" in argv
    summary = tick(force=force)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if not summary.get("errors") else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
