#!/usr/bin/env python3
"""调度器岗位 — 配置驱动，与具体 AG 编制解耦。

真源：data/scheduler-config.json + data/team-members.json
换人代班：只改 scheduler-config.active.memberId，不发布代码。
"""
from __future__ import annotations

import json
import os
import subprocess
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
SCHEDULER_CONFIG = VC / "data" / "scheduler-config.json"
TEAM_MEMBERS = VC / "data" / "team-members.json"
OPENCLAW_CONFIG = Path("/home/cx/.openclaw/openclaw.json")
OPENCLAW_HOME = OPENCLAW_CONFIG.parent
GATEWAY_HEALTH_URL = "http://127.0.0.1:18789/health"
GATEWAY_INVOKE_URL = "http://127.0.0.1:18789/tools/invoke"
EMBEDDED_FALLBACK_MARKERS = (
    "EMBEDDED FALLBACK",
    "pairing required",
    "scope upgrade pending approval",
)
ANNOUNCE_SKIP_MARKERS = ("ANNOUNCE_SKIP",)

SCHEDULER_REF = frozenset({"@scheduler", "scheduler", "$scheduler"})
OPENCLAW_BIN = Path("/home/cx/.local/bin/openclaw")
OPENCLAW_AGENT_FALLBACK = "cursor-agent"
_known_openclaw_agents: set[str] | None = None
_registered_openclaw_agents: set[str] | None = None


def _now() -> str:
    return datetime.now().astimezone().isoformat()


def _load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def load_scheduler_config() -> dict:
    return _load_json(SCHEDULER_CONFIG)


def load_team_members() -> dict[str, dict]:
    data = _load_json(TEAM_MEMBERS)
    return {m["memberId"]: m for m in data.get("members", []) if m.get("memberId")}


def member_record(member_id: str) -> dict | None:
    return load_team_members().get(member_id)


def is_scheduler_ref(value: str) -> bool:
    return (value or "").strip() in SCHEDULER_REF


def active_scheduler() -> dict:
    """当前在岗调度器（编制 + OpenClaw agentId）。"""
    cfg = load_scheduler_config()
    mid = (cfg.get("active") or {}).get("memberId", "ag-main")
    mem = member_record(mid) or {}
    return {
        "memberId": mid,
        "displayName": mem.get("displayName", mid),
        "openclawAgentId": mem.get("openclawAgentId", "main"),
        "orgRole": mem.get("orgRole"),
        "channel": mem.get("channel"),
    }


def resolve_assignee_ref(ref: str) -> str:
    """@scheduler → 当前 active.memberId；其它原样返回。"""
    if is_scheduler_ref(ref):
        return active_scheduler()["memberId"]
    return (ref or "").strip()


def resolve_spawn_agent(rule: dict) -> str:
    """分派规则 → OpenClaw agentId；@scheduler 或缺省走 active 调度器。"""
    agent = rule.get("openclawAgentId")
    if agent and not is_scheduler_ref(str(agent)):
        return str(agent)
    assignee = rule.get("assignee", "")
    if is_scheduler_ref(str(assignee)):
        return active_scheduler()["openclawAgentId"]
    mem = member_record(resolve_assignee_ref(str(assignee)))
    if mem and mem.get("openclawAgentId"):
        return mem["openclawAgentId"]
    return active_scheduler()["openclawAgentId"]


def runtime_paths() -> dict:
    cfg = load_scheduler_config()
    rt = cfg.get("runtime") or {}
    return {
        "queue": VC / rt.get("queue", "data/.scheduler-dispatch-queue.jsonl"),
        "wake": VC / rt.get("wake", "data/.scheduler-wake.json"),
        "dispatchLog": VC / rt.get("dispatchLog", "data/scheduler-dispatch-log.jsonl"),
        "spawnLog": VC / rt.get("spawnLog", "data/scheduler-spawn.log"),
        "pendingStatus": rt.get("pendingStatus", "pending_scheduler_spawn"),
        "legacyPendingStatus": rt.get("legacyPendingStatus", "pending_po_spawn"),
    }


def pending_statuses() -> tuple[str, ...]:
    rt = runtime_paths()
    return (rt["pendingStatus"], rt["legacyPendingStatus"])


def is_pending_scheduler(status: str) -> bool:
    return status in pending_statuses()


def load_gateway_token(openclaw_cfg: dict | None = None) -> str | None:
    env = (os.environ.get("OPENCLAW_GATEWAY_TOKEN") or "").strip()
    if env:
        return env
    cfg_token = ((openclaw_cfg or {}).get("gateway") or {}).get("auth", {}).get("token")
    if cfg_token:
        return str(cfg_token).strip()
    oc = _load_json(OPENCLAW_CONFIG)
    return str(((oc.get("gateway") or {}).get("auth") or {}).get("token") or "").strip() or None


def gateway_invoke_url(openclaw_cfg: dict | None = None) -> str:
    custom = ((openclaw_cfg or {}).get("gateway") or {}).get("invoke_url")
    return str(custom).strip() if custom else GATEWAY_INVOKE_URL


def session_key_for_agent(agent_id: str) -> str:
    return f"agent:{agent_id}:main"


def sessions_store_path(agent_id: str) -> Path:
    return OPENCLAW_HOME / "agents" / agent_id / "sessions" / "sessions.json"


def load_delivery_config() -> dict:
    return load_scheduler_config().get("delivery") or {}


def resolve_delivery_surface() -> str:
    return str(load_delivery_config().get("surface") or "webchat").strip().lower()


def resolve_webchat_session_key(agent_id: str) -> str | None:
    """OpenClaw Control UI WebChat 会话（互搏/小脑通知所在面）。"""
    delivery = load_delivery_config()
    pinned = delivery.get("sessionKey")
    if pinned and str(pinned).strip().lower() not in ("auto", "@auto", ""):
        return str(pinned).strip()
    store = _load_json(sessions_store_path(agent_id))
    best_key: str | None = None
    best_score = -1
    prefix = f"agent:{agent_id}:"
    for key, row in store.items():
        if not isinstance(row, dict) or not str(key).startswith(prefix):
            continue
        # subagent 会话走 A2A，Gateway 常拒；优先 dashboard/main
        if ":subagent:" in str(key):
            continue
        ch = (
            (row.get("deliveryContext") or {}).get("channel")
            or (row.get("origin") or {}).get("provider")
            or (row.get("origin") or {}).get("surface")
            or row.get("lastChannel")
        )
        if ch != "webchat":
            continue
        ts = int(row.get("updatedAt") or row.get("lastInteractionAt") or 0)
        score = ts + (1_000_000_000_000 if ":dashboard:" in str(key) else 0)
        if score > best_score:
            best_score = score
            best_key = str(key)
    return best_key


def resolve_spawn_session(agent_id: str) -> tuple[str, str]:
    """返回 (sessionKey, surface)。默认 webchat dashboard 会话，与 Control UI 互搏一致。"""
    surface = resolve_delivery_surface()
    if surface == "webchat":
        webchat_key = resolve_webchat_session_key(agent_id)
        if webchat_key:
            return webchat_key, "webchat"
        return session_key_for_agent(agent_id), "webchat_fallback_main"
    return session_key_for_agent(agent_id), surface or "feishu"


def resolve_channel_delivery_target(agent_id: str, session_key: str | None = None) -> dict | None:
    """从会话持久化路由解析外渠投递目标（飞书等；WebChat 不走 message send）。"""
    session_key = session_key or session_key_for_agent(agent_id)
    store = _load_json(sessions_store_path(agent_id))
    row = store.get(session_key) or {}
    ctx = row.get("deliveryContext") or {}
    origin = row.get("origin") or {}
    channel = ctx.get("channel") or origin.get("provider") or origin.get("surface")
    to = ctx.get("to") or origin.get("from")
    account_id = ctx.get("accountId") or origin.get("accountId")
    if channel and to:
        out = {"channel": str(channel), "to": str(to)}
        if account_id:
            out["accountId"] = str(account_id)
        return out
    return None


def check_openclaw_gateway() -> dict:
    try:
        with urllib.request.urlopen(GATEWAY_HEALTH_URL, timeout=3) as r:
            body = r.read().decode("utf-8", errors="replace")
            ok = r.status == 200 and '"ok":true' in body.replace(" ", "")
            return {"ok": ok, "status": r.status, "body": body[:120]}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def gateway_invoke_tool(
    tool: str,
    args: dict,
    *,
    openclaw_cfg: dict | None = None,
    timeout_sec: float = 12,
) -> dict:
    token = load_gateway_token(openclaw_cfg)
    if not token:
        return {"ok": False, "error": "missing_gateway_token"}
    body = json.dumps({"tool": tool, "args": args}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        gateway_invoke_url(openclaw_cfg),
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as r:
            raw = r.read().decode("utf-8", errors="replace")
            try:
                return json.loads(raw)
            except json.JSONDecodeError:
                return {"ok": False, "error": "invalid_gateway_json", "raw": raw[:240]}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace") if e.fp else ""
        return {"ok": False, "error": f"http_{e.code}", "raw": raw[:240]}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def parse_message_send_result(invoke_resp: dict) -> dict:
    if not invoke_resp.get("ok"):
        return {
            "ok": False,
            "error": invoke_resp.get("error") or "gateway_invoke_failed",
            "raw": invoke_resp,
        }
    details = ((invoke_resp.get("result") or {}).get("details")) or {}
    if not details:
        content = ((invoke_resp.get("result") or {}).get("content")) or []
        for item in content:
            if not isinstance(item, dict) or item.get("type") != "text":
                continue
            try:
                details = json.loads(str(item.get("text") or "{}"))
                break
            except json.JSONDecodeError:
                continue
    send_ok = bool(details.get("ok")) and bool(details.get("messageId") or details.get("chatId"))
    return {
        "ok": send_ok,
        "channel": details.get("channel"),
        "messageId": details.get("messageId"),
        "chatId": details.get("chatId"),
        "error": None if send_ok else (details.get("error") or "message_send_failed"),
        "raw": details,
    }


def gateway_message_send(
    message: str,
    *,
    channel: str,
    to: str,
    account_id: str | None = None,
    openclaw_cfg: dict | None = None,
    timeout_sec: float = 12,
) -> dict:
    args: dict = {
        "action": "send",
        "channel": channel,
        "to": to,
        "message": message,
    }
    if account_id:
        args["accountId"] = account_id
    invoke_resp = gateway_invoke_tool("message", args, openclaw_cfg=openclaw_cfg, timeout_sec=timeout_sec)
    parsed = parse_message_send_result(invoke_resp)
    return {"invoke": invoke_resp, "parsed": parsed}


def parse_sessions_send_result(invoke_resp: dict) -> dict:
    if not invoke_resp.get("ok"):
        return {
            "ok": False,
            "error": invoke_resp.get("error") or "gateway_invoke_failed",
            "raw": invoke_resp,
        }
    details = ((invoke_resp.get("result") or {}).get("details")) or {}
    if not details:
        content = ((invoke_resp.get("result") or {}).get("content")) or []
        for item in content:
            if not isinstance(item, dict) or item.get("type") != "text":
                continue
            try:
                details = json.loads(str(item.get("text") or "{}"))
                break
            except json.JSONDecodeError:
                continue
    status = str(details.get("status") or "")
    delivery = details.get("delivery") or {}
    if status in ("forbidden", "error", "failed"):
        return {
            "ok": False,
            "status": status,
            "runId": details.get("runId"),
            "sessionKey": details.get("sessionKey"),
            "delivery": delivery,
            "reply": details.get("reply"),
            "error": details.get("error") or f"unexpected_status:{status}",
        }
    spawn_ok = status in ("accepted", "ok")
    return {
        "ok": spawn_ok,
        "status": status,
        "runId": details.get("runId"),
        "sessionKey": details.get("sessionKey"),
        "delivery": delivery,
        "reply": details.get("reply"),
        "error": None if spawn_ok else (details.get("error") or f"unexpected_status:{status or 'missing'}"),
    }


def _gateway_tool_details(invoke_resp: dict) -> dict:
    details = ((invoke_resp.get("result") or {}).get("details")) or {}
    if details:
        return details if isinstance(details, dict) else {}
    content = ((invoke_resp.get("result") or {}).get("content")) or []
    for item in content:
        if not isinstance(item, dict) or item.get("type") != "text":
            continue
        try:
            parsed = json.loads(str(item.get("text") or "{}"))
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return {}


def parse_sessions_history_result(invoke_resp: dict) -> dict:
    if not invoke_resp.get("ok"):
        return {
            "ok": False,
            "error": invoke_resp.get("error") or "gateway_invoke_failed",
            "raw": invoke_resp,
        }
    details = _gateway_tool_details(invoke_resp)
    messages = details.get("messages") or details.get("items") or []
    if not isinstance(messages, list):
        messages = []
    return {
        "ok": True,
        "messages": messages,
        "sessionKey": details.get("sessionKey") or details.get("key"),
        "truncated": bool(details.get("truncated")),
        "raw": details,
    }


def _message_text(msg: dict) -> str:
    content = msg.get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text":
                parts.append(str(block.get("text") or ""))
        return "\n".join(p for p in parts if p).strip()
    return str(content or "").strip()


def latest_assistant_reply_from_history(messages: list, *, min_chars: int = 8) -> str:
    for msg in reversed(messages):
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "").lower()
        if role not in ("assistant", "agent"):
            continue
        text = _message_text(msg)
        if len(text) >= min_chars:
            return text
    return ""


def resolve_session_transcript_path(agent_id: str, session_key: str | None = None) -> Path | None:
    sk = session_key or session_key_for_agent(agent_id)
    store = _load_json(sessions_store_path(agent_id))
    row = store.get(sk) if isinstance(store, dict) else None
    if not isinstance(row, dict):
        return None
    session_file = str(row.get("sessionFile") or "").strip()
    if session_file:
        path = Path(session_file)
        if path.is_file():
            return path
        alt = OPENCLAW_HOME / session_file.lstrip("/") if session_file.startswith("/") else OPENCLAW_HOME / session_file
        if alt.is_file():
            return alt
    sid = str(row.get("sessionId") or "").strip()
    if sid:
        path = OPENCLAW_HOME / "agents" / agent_id / "sessions" / f"{sid}.jsonl"
        if path.is_file():
            return path
    return None


def _jsonl_message_text(row: dict) -> str:
    msg = row.get("message") if isinstance(row.get("message"), dict) else row
    if not isinstance(msg, dict):
        return ""
    return _message_text(msg)


def transcript_line_count(path: Path) -> int:
    if not path.is_file():
        return 0
    return len(path.read_text(encoding="utf-8", errors="replace").splitlines())


def latest_assistant_from_transcript(
    path: Path,
    *,
    baseline: str = "",
    tail_lines: int = 120,
    min_chars: int = 1,
    after_line: int = 0,
) -> str:
    """投递后取最新一条 assistant（非最长历史段，避免误收旧答复）。"""
    if not path.is_file():
        return ""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    start = max(0, int(after_line or 0))
    scan = lines[start:][-tail_lines:]
    baseline = (baseline or "").strip()
    for line in reversed(scan):
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("type") not in (None, "message"):
            continue
        msg = row.get("message") if isinstance(row.get("message"), dict) else row
        role = str((msg or {}).get("role") or "").lower()
        if role != "assistant":
            continue
        text = _jsonl_message_text(row).strip()
        if len(text) < min_chars:
            continue
        if baseline and text == baseline:
            continue
        return text
    return ""


def assistant_reply_after_transcript_line(
    path: Path,
    after_line: int,
    *,
    tail_lines: int = 200,
    min_chars: int = 1,
) -> str:
    """仅收割投递后新增的 assistant（同 turn 多段取最长）。"""
    if not path.is_file():
        return ""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    start = max(0, int(after_line or 0))
    scan = lines[start:][-tail_lines:]
    best = ""
    for line in scan:
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("type") not in (None, "message"):
            continue
        msg = row.get("message") if isinstance(row.get("message"), dict) else row
        role = str((msg or {}).get("role") or "").lower()
        if role != "assistant":
            continue
        text = _jsonl_message_text(row).strip()
        if len(text) < min_chars:
            continue
        if len(text) > len(best):
            best = text
    return best


def longest_assistant_from_transcript(
    path: Path,
    *,
    baseline: str = "",
    tail_lines: int = 200,
    min_chars: int = 1,
) -> str:
    """投递后 session 内最长 assistant 段（合并多轮 tool 中间语），避免只收割「我来读取…」。"""
    if not path.is_file():
        return ""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    best = ""
    for line in lines[-tail_lines:]:
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("type") not in (None, "message"):
            continue
        msg = row.get("message") if isinstance(row.get("message"), dict) else row
        role = str((msg or {}).get("role") or "").lower()
        if role != "assistant":
            continue
        text = _jsonl_message_text(row)
        if len(text) < min_chars:
            continue
        if baseline and text == baseline:
            continue
        if len(text) > len(best):
            best = text
    return best


def fetch_gateway_session_reply(
    session_key: str,
    *,
    agent_id: str = "",
    openclaw_cfg: dict | None = None,
    limit: int = 8,
    baseline: str = "",
    after_transcript_line: int = 0,
) -> dict:
    aid = agent_id or (session_key.split(":")[1] if session_key.startswith("agent:") else "")
    transcript = resolve_session_transcript_path(aid, session_key) if aid else None
    if transcript:
        if after_transcript_line:
            reply = assistant_reply_after_transcript_line(
                transcript,
                after_transcript_line,
            )
        elif baseline:
            reply = longest_assistant_from_transcript(transcript, baseline=baseline)
        else:
            reply = latest_assistant_from_transcript(transcript)
        if reply:
            return {
                "ok": True,
                "reply": reply,
                "sessionKey": session_key,
                "source": "transcript",
                "path": str(transcript),
            }

    invoke_resp = gateway_invoke_tool(
        "sessions_history",
        {"sessionKey": session_key, "limit": limit},
        openclaw_cfg=openclaw_cfg,
        timeout_sec=min(8.0, float((openclaw_cfg or {}).get("gateway_invoke_timeout_sec") or 8)),
    )
    parsed = parse_sessions_history_result(invoke_resp)
    if not parsed.get("ok"):
        return {
            "ok": False,
            "error": parsed.get("error"),
            "invoke": invoke_resp,
            "parsed": parsed,
            "source": "sessions_history",
        }
    reply = latest_assistant_reply_from_history(parsed.get("messages") or [], min_chars=1)
    if baseline and reply == baseline:
        reply = ""
    return {
        "ok": bool(reply.strip()),
        "reply": reply,
        "sessionKey": session_key,
        "invoke": invoke_resp,
        "parsed": parsed,
        "source": "sessions_history",
    }


def spawn_log_has_embedded_fallback(lines: int = 80) -> dict:
    """扫描 spawn 日志：CLI embedded / pairing 失败不得冒充成功。"""
    spawn_log = runtime_paths()["spawnLog"]
    if not spawn_log.is_file():
        return {"ok": True, "hits": [], "announce_skips": [], "log": str(spawn_log)}
    tail = spawn_log.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]
    hits = [ln for ln in tail if any(m in ln for m in EMBEDDED_FALLBACK_MARKERS)]
    announce_skips = [ln for ln in tail if any(m in ln for m in ANNOUNCE_SKIP_MARKERS)]
    return {
        "ok": not hits,
        "hits": hits[-5:],
        "announce_skips": announce_skips[-3:],
        "log": str(spawn_log.relative_to(VC)),
    }


def append_dispatch_log(entry: dict) -> None:
    entry.setdefault("ts", _now())
    path = runtime_paths()["dispatchLog"]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def build_spawn_prompt(issue_id: str, body: str) -> str:
    cfg = load_scheduler_config()
    sch = active_scheduler()
    tpl = cfg.get("promptHeader") or (
        "【调度器·问题单 {issue_id}】你是 {display_name}（agent={agent_id}）。\n\n"
    )
    header = tpl.format(
        issue_id=issue_id,
        display_name=sch["displayName"],
        agent_id=sch["openclawAgentId"],
        member_id=sch["memberId"],
    )
    text = header + "\n\n" + (body or "")[:3800]
    try:
        from scheduling_input_lib import load_scheduling_input  # noqa: E402

        brief = (load_scheduling_input().get("brief") or "").strip()
        if brief:
            text += "\n\n" + brief[:2400]
    except Exception:
        pass
    return text


def load_registered_openclaw_agents(*, refresh: bool = False) -> set[str]:
    """OpenClaw gateway 真实注册的 agent id（不含编制表里的「意图 id」）。"""
    global _registered_openclaw_agents
    if _registered_openclaw_agents is not None and not refresh:
        return _registered_openclaw_agents
    registered: set[str] = set()
    if OPENCLAW_BIN.is_file():
        try:
            p = subprocess.run(
                [str(OPENCLAW_BIN), "agents", "list", "--json"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            raw = (p.stdout or "").strip()
            if raw.startswith("["):
                for row in json.loads(raw):
                    aid = row.get("id") if isinstance(row, dict) else None
                    if aid:
                        registered.add(str(aid))
            elif raw.startswith("{"):
                data = json.loads(raw)
                for row in data.get("agents") or data.get("items") or []:
                    aid = row.get("id") if isinstance(row, dict) else None
                    if aid:
                        registered.add(str(aid))
            else:
                for line in (p.stdout or "").splitlines():
                    m = line.strip()
                    if m.startswith("- "):
                        registered.add(m[2:].split()[0])
        except (subprocess.TimeoutExpired, OSError, json.JSONDecodeError):
            pass
    if not registered:
        registered = {
            "main",
            "cursor-agent",
            "claude-agent",
            "qwen",
            "vp-agent",
        }
    _registered_openclaw_agents = registered
    return registered


def load_known_openclaw_agents(*, refresh: bool = False) -> set[str]:
    """投递路由可用 id = 已注册 + 编制/总裁台配置（用于 UI 展示，不可代替 registered 门禁）。"""
    global _known_openclaw_agents
    if _known_openclaw_agents is not None and not refresh:
        return _known_openclaw_agents
    known = set(load_registered_openclaw_agents(refresh=refresh))
    for m in load_team_members().values():
        aid = m.get("openclawAgentId")
        if aid:
            known.add(str(aid))
    pres_cfg = _load_json(VC / "data" / "president-channel-config.json")
    for route in (pres_cfg.get("routes") or {}).values():
        aid = route.get("openclawAgentId")
        if aid:
            known.add(str(aid))
    _known_openclaw_agents = known
    return known


def resolve_member_openclaw_agent(member_id: str) -> str | None:
    """interview-openclaw-route 已注册成员 → 真实 OpenClaw agentId（避免误落 cursor-agent）。"""
    route_path = VC / "data" / "interview-openclaw-route.json"
    if not route_path.is_file():
        return None
    try:
        route = json.loads(route_path.read_text(encoding="utf-8"))
        mem = (route.get("members") or {}).get((member_id or "").strip())
        if mem and mem.get("openclawAgentId"):
            return str(mem["openclawAgentId"])
    except (json.JSONDecodeError, OSError):
        pass
    return None


def normalize_openclaw_agent_id(agent_id: str, *, member_id: str = "") -> str:
    aid = (agent_id or "").strip()
    if not aid or aid in SCHEDULER_REF:
        return aid
    registered = load_registered_openclaw_agents()
    if aid in registered:
        return aid
    routed = resolve_member_openclaw_agent(member_id) if member_id else None
    if routed and routed in registered:
        return routed
    row = member_record(member_id or "")
    intended = str((row or {}).get("openclawAgentId") or "").strip()
    if intended and intended in registered:
        return intended
    # 禁止未注册 id 误落 cursor-agent/main（曾导致陈方弦消息进 main session）
    if member_id and member_id not in ("ag-main", "ag-cursor-agent"):
        return ""
    return OPENCLAW_AGENT_FALLBACK


def resolve_openclaw_bin(openclaw_cfg: dict | None = None) -> Path:
    """总裁台/调度 openclaw 可执行文件（兼容 openclaw_bin / bin）。"""
    cfg = openclaw_cfg or {}
    for key in ("openclaw_bin", "bin", "openclawBin"):
        val = str(cfg.get(key) or "").strip()
        if val:
            p = Path(val)
            if p.is_file():
                return p
    if OPENCLAW_BIN.is_file():
        return OPENCLAW_BIN
    return Path("/usr/bin/openclaw")


def normalize_openclaw_runtime_cfg(openclaw_cfg: dict | None = None) -> dict:
    """统一 timeout / bin 字段，避免 president 45s 与 CLI 路径不一致。"""
    cfg = dict(openclaw_cfg or {})
    if cfg.get("openclaw_bin") and not cfg.get("bin"):
        cfg["bin"] = cfg["openclaw_bin"]
    base_timeout = int(cfg.get("timeout_sec") or cfg.get("openclaw_local_timeout_sec") or 120)
    cfg["timeout_sec"] = max(base_timeout, 120)
    return cfg


def parse_openclaw_cli_response(raw: str) -> str:
    """从 openclaw agent --json 提取可读正文（payloads[].text / meta.finalAssistantVisibleText）。"""
    text = (raw or "").strip()
    if not text:
        return ""
    if not text.startswith("{"):
        return text
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return text

    def _payload_text(node: dict) -> str:
        payloads = node.get("payloads") or []
        parts = [str(p.get("text") or "").strip() for p in payloads if p.get("text")]
        return "\n".join(parts).strip()

    def _meta_visible(node: dict) -> str:
        meta = node.get("meta") or {}
        return str(
            meta.get("finalAssistantVisibleText")
            or meta.get("finalAssistantRawText")
            or ""
        ).strip()

    for node in (parsed, parsed.get("result") if isinstance(parsed.get("result"), dict) else {}):
        if not isinstance(node, dict):
            continue
        body = _payload_text(node)
        if body:
            return body
        visible = _meta_visible(node)
        if visible and visible not in {"NO_REPLY", "NO_RESPONSE"}:
            return visible

    return str(parsed.get("response") or parsed.get("text") or "").strip()


def openclaw_cli_response_complete(raw: str) -> bool:
    """stdout 已含完整 JSON 回执（openclaw 父进程可能仍挂起）。"""
    text = (raw or "").strip()
    if not text.startswith("{"):
        return bool(text)
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return False

    def _node_complete(node: dict) -> bool:
        meta = node.get("meta") or {}
        completion = meta.get("completion") or {}
        stop = str(completion.get("stopReason") or meta.get("stopReason") or "").strip()
        if stop in {"stop", "end_turn", "completed"}:
            return True
        if meta.get("isError") is True:
            return True
        visible = str(meta.get("finalAssistantVisibleText") or "").strip()
        if visible and visible not in {"NO_REPLY", "NO_RESPONSE"}:
            return True
        payloads = node.get("payloads") or []
        if payloads and any(str(p.get("text") or "").strip() for p in payloads):
            if stop or meta.get("durationMs") is not None:
                return True
        return False

    if str(parsed.get("status") or "").strip().lower() in {"ok", "completed", "complete"}:
        result = parsed.get("result")
        if isinstance(result, dict) and (_node_complete(result) or parse_openclaw_cli_response(text)):
            return True
    if _node_complete(parsed):
        return True
    return False


def _openclaw_agent_cli_cmd(
    agent_id: str,
    prompt: str,
    openclaw_cfg: dict,
    *,
    session_key: str | None = None,
    model: str = "",
) -> list[str]:
    cfg = normalize_openclaw_runtime_cfg(openclaw_cfg)
    bin_path = resolve_openclaw_bin(cfg)
    sk = session_key or session_key_for_agent(agent_id)
    timeout = int(cfg.get("timeout_sec") or 120)
    cmd = [
        str(bin_path),
        "agent",
        "--agent",
        agent_id,
        "--session-key",
        sk,
        "-m",
        prompt[:4000],
        "--json",
        "--timeout",
        str(timeout),
    ]
    model = (model or "").strip()
    if model:
        cmd.extend(["--model", model])
    return cmd


def _resolve_cursor_proxy_model(model: str, proxy: dict) -> str:
    """18793 proxy 短名；composer-2-fast 已下线，映射 composer-2.5-fast。"""
    legacy = {"composer-2-fast": "composer-2.5-fast"}
    model = (model or "").strip()
    proxy_default = str(proxy.get("model") or "composer-2.5-fast").strip()
    proxy_default = legacy.get(proxy_default, proxy_default)
    if not model or model in ("auto", "cursor-local/auto"):
        return proxy_default
    if model.startswith("cursor-local/"):
        tail = model.split("/", 1)[-1].strip()
        if tail in ("auto", ""):
            return proxy_default
        return legacy.get(tail, tail)
    return legacy.get(model, model)


def _compact_proxy_prompt(prompt: str, *, max_chars: int = 2200) -> str:
    text = (prompt or "").strip()
    if len(text) <= max_chars:
        return text
    head = text[:1400].rstrip()
    tail = text[-600:].lstrip()
    return head + "\n\n…（中间省略，避免 proxy 超时）…\n\n" + tail


def _deliver_president_cursor_proxy(
    *,
    prompt: str,
    openclaw_cfg: dict,
    issue_id: str,
    member_id: str,
    agent_id: str,
    model: str,
) -> dict:
    import urllib.error
    import urllib.request

    proxy = (openclaw_cfg or {}).get("cursor_proxy") or {}
    base = str(proxy.get("base_url") or "").rstrip("/")
    if not base:
        return {"ok": False, "error": "no_cursor_proxy", "backend": "cursor_proxy"}
    model = _resolve_cursor_proxy_model(model, proxy)
    timeout = int(proxy.get("timeout_sec") or 90)
    prompt = _compact_proxy_prompt(prompt)
    body = json.dumps(
        {
            "model": model,
            "messages": [{"role": "user", "content": prompt[:3500]}],
            "stream": False,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{base}/chat/completions",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw)
            reply = (
                ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            ).strip()
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as e:
        out = {"ok": False, "backend": "cursor_proxy", "model": model, "error": str(e)}
        append_dispatch_log({**out, "action": "spawn_fail", "issueId": issue_id})
        return out
    if not reply:
        out = {"ok": False, "backend": "cursor_proxy", "model": model, "error": "empty_reply"}
        append_dispatch_log({**out, "action": "spawn_fail", "issueId": issue_id})
        return out
    out = {
        "ok": True,
        "mode": "president_cursor_proxy",
        "backend": "cursor_proxy",
        "model": model,
        "agentId": agent_id,
        "memberId": member_id,
        "issueId": issue_id,
        "responseText": reply,
        "status": "completed",
        "note": "Cursor proxy 同步回复",
    }
    append_dispatch_log({**out, "action": "spawn_ok", "promptHead": prompt[:240]})
    return out


def deliver_via_openclaw_agent_cli(
    agent_id: str,
    prompt: str,
    openclaw_cfg: dict,
    *,
    issue_id: str = "",
    session_key: str | None = None,
    async_mode: bool = False,
    model: str = "",
) -> dict:
    """经 Gateway 的 openclaw agent CLI（显式 session-key；可选异步 Popen）。"""
    cfg = normalize_openclaw_runtime_cfg(openclaw_cfg)
    timeout = int(cfg.get("timeout_sec") or 120)
    sk = session_key or session_key_for_agent(agent_id)
    cmd = _openclaw_agent_cli_cmd(agent_id, prompt, cfg, session_key=sk, model=model)
    try:
        if async_mode:
            out_path = VC / "data" / f".president-cli-{issue_id or 'run'}.stdout.json"
            out_path.parent.mkdir(parents=True, exist_ok=True)
            with out_path.open("w", encoding="utf-8") as out_f:
                proc = subprocess.Popen(
                    cmd,
                    stdout=out_f,
                    stderr=subprocess.PIPE,
                    text=True,
                    cwd=str(VC),
                )
            return {
                "ok": True,
                "mode": "openclaw_agent_cli_async",
                "agentId": agent_id,
                "issueId": issue_id,
                "sessionKey": sk,
                "pid": proc.pid,
                "stdoutPath": str(out_path.relative_to(VC)),
                "status": "submitted",
                "responseText": "",
                "responseHead": "",
            }
        p = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout + 15,
            cwd=str(VC),
        )
        raw = (p.stdout or "").strip()
        err = (p.stderr or "").strip()
        response = parse_openclaw_cli_response(raw) or raw
        ok = p.returncode == 0 and bool(response.strip())
        out = {
            "ok": ok,
            "mode": "openclaw_agent_cli",
            "agentId": agent_id,
            "issueId": issue_id,
            "sessionKey": sk,
            "responseText": response,
            "responseHead": str(response)[:400],
            "exitCode": p.returncode,
        }
        if not ok and err:
            out["error"] = err[:400]
        return out
    except subprocess.TimeoutExpired:
        return {"ok": False, "mode": "openclaw_agent_cli", "error": f"timeout_{timeout}s", "sessionKey": sk}
    except OSError as e:
        return {"ok": False, "mode": "openclaw_agent_cli", "error": str(e), "sessionKey": sk}


def deliver_president_openclaw(
    *,
    agent_id: str,
    member_id: str,
    prompt: str,
    openclaw_cfg: dict,
    issue_id: str = "",
    async_mode: bool = True,
    backend: str = "openclaw_gateway",
    model: str = "",
) -> dict:
    """总裁台 → 成员 AG：可选 Gateway / CLI(+model) / cursor_proxy。"""
    cfg = normalize_openclaw_runtime_cfg(openclaw_cfg)
    agent_id = normalize_openclaw_agent_id(agent_id, member_id=member_id)
    if not agent_id:
        return {"ok": False, "error": "openclaw_agent_not_registered", "memberId": member_id}

    session_key = session_key_for_agent(agent_id)
    backend = (backend or "openclaw_gateway").strip()
    model = (model or "").strip()

    if backend == "cursor_proxy":
        return _deliver_president_cursor_proxy(
            prompt=prompt,
            openclaw_cfg=cfg,
            issue_id=issue_id,
            member_id=member_id,
            agent_id=agent_id,
            model=model,
        )

    use_cli = backend == "openclaw_cli"
    if use_cli:
        cli = deliver_via_openclaw_agent_cli(
            agent_id,
            prompt,
            cfg,
            issue_id=issue_id,
            session_key=session_key,
            async_mode=async_mode,
            model=model,
        )
        cli["backend"] = backend or "openclaw_cli"
        cli["model"] = model or None
        cli["memberId"] = member_id
        cli["surface"] = "president_openclaw_cli"
        if cli.get("ok"):
            cli["note"] = (
                "已投递 OpenClaw CLI（可指定 model），点刷新看回复"
                if async_mode
                else "已收到 OpenClaw CLI 回复"
            )
            append_dispatch_log({**cli, "action": "spawn_ok", "promptHead": prompt[:240]})
        else:
            append_dispatch_log({**cli, "action": "spawn_fail", "promptHead": prompt[:240]})
        return cli

    gw = check_openclaw_gateway()

    if gw.get("ok"):
        invoke_resp = gateway_invoke_tool(
            "sessions_send",
            {
                "sessionKey": session_key,
                "message": prompt[:4000],
                "timeoutSeconds": 0,
            },
            openclaw_cfg=cfg,
            timeout_sec=float(cfg.get("gateway_invoke_timeout_sec") or 15),
        )
        parsed = parse_sessions_send_result(invoke_resp)
        if parsed.get("ok"):
            out = {
                "ok": True,
                "mode": "president_gateway_send",
                "surface": "gateway_async",
                "agentId": agent_id,
                "memberId": member_id,
                "sessionKey": parsed.get("sessionKey") or session_key,
                "runId": parsed.get("runId"),
                "issueId": issue_id,
                "gateway": gw,
                "delivery": parsed,
                "status": "submitted",
                "note": "已投递 OpenClaw Gateway（热路径），点刷新看回复",
            }
            append_dispatch_log({**out, "action": "spawn_ok", "promptHead": prompt[:240]})
            return out

    cli = deliver_via_openclaw_agent_cli(
        agent_id,
        prompt,
        cfg,
        issue_id=issue_id,
        session_key=session_key,
        async_mode=async_mode,
    )
    cli["gateway"] = gw
    cli["memberId"] = member_id
    cli["surface"] = "president_gateway_cli_async" if async_mode else "president_gateway_cli"
    if cli.get("ok"):
        cli["note"] = (
            "已投递 OpenClaw（Gateway CLI 异步），点刷新看回复"
            if async_mode
            else "已收到回复（见聊天区）"
        )
        append_dispatch_log({**cli, "action": "spawn_ok", "promptHead": prompt[:240]})
    else:
        append_dispatch_log({**cli, "action": "spawn_fail", "promptHead": prompt[:240]})
    return cli


def is_president_direct_dispatch(issue_id: str) -> bool:
    """总裁台 president-chat-* 标识（投递面见 deliver_president_openclaw）。"""
    return str(issue_id or "").startswith("president-chat-")


def deliver_scheduler_async(
    prompt: str,
    openclaw_cfg: dict,
    *,
    issue_id: str = "",
    agent_id: str | None = None,
    member_id: str = "",
) -> dict:
    """唤醒调度器并在正确「面」可见。

    - president-chat-*：deliver_president_openclaw（Gateway 热路径，异步）
    - webchat（默认）：sessions_send → agent:main:dashboard:*
    - feishu：sessions_send 唤醒 + message(send) 直投飞书（绕过 ANNOUNCE_SKIP）
    """
    sch = active_scheduler()
    agent_id = normalize_openclaw_agent_id(agent_id or sch["openclawAgentId"], member_id=member_id)
    cfg = normalize_openclaw_runtime_cfg(openclaw_cfg)

    if is_president_direct_dispatch(issue_id) and agent_id and agent_id != sch.get("openclawAgentId"):
        return deliver_president_openclaw(
            agent_id=agent_id,
            member_id=member_id,
            prompt=prompt,
            openclaw_cfg=cfg,
            issue_id=issue_id,
            async_mode=True,
        )

    gw = check_openclaw_gateway()
    if not gw.get("ok"):
        out = {
            "ok": False,
            "error": "gateway_down",
            "gateway": gw,
            "issueId": issue_id,
            "scheduler": sch,
        }
        append_dispatch_log({**out, "action": "spawn_fail"})
        return out

    token = load_gateway_token(openclaw_cfg)
    if not token:
        out = {
            "ok": False,
            "error": "missing_gateway_token",
            "issueId": issue_id,
            "scheduler": sch,
        }
        append_dispatch_log({**out, "action": "spawn_fail"})
        return out

    full_prompt = build_spawn_prompt(issue_id, prompt)
    if agent_id == sch.get("openclawAgentId"):
        webchat_key = resolve_webchat_session_key(agent_id)
        session_key, surface = (
            (webchat_key, "webchat")
            if webchat_key
            else (session_key_for_agent(agent_id), "webchat_fallback_main")
        )
    else:
        session_key, surface = resolve_spawn_session(agent_id)
    timeout_sec = float((openclaw_cfg or {}).get("gateway_invoke_timeout_sec", 15))
    invoke_resp = gateway_invoke_tool(
        "sessions_send",
        {
            "sessionKey": session_key,
            "message": full_prompt,
            "timeoutSeconds": 0,
        },
        openclaw_cfg=openclaw_cfg,
        timeout_sec=timeout_sec,
    )
    parsed = parse_sessions_send_result(invoke_resp)
    if not parsed.get("ok") and "agentToAgent" in str(parsed.get("error") or ""):
        fallback_key = session_key_for_agent(agent_id)
        if fallback_key != session_key:
            session_key = fallback_key
            surface = "webchat_fallback_main"
            invoke_resp = gateway_invoke_tool(
                "sessions_send",
                {
                    "sessionKey": session_key,
                    "message": full_prompt,
                    "timeoutSeconds": 0,
                },
                openclaw_cfg=openclaw_cfg,
                timeout_sec=timeout_sec,
            )
            parsed = parse_sessions_send_result(invoke_resp)

    channel_send: dict | None = None
    channel_parsed: dict | None = None
    channel_target: dict | None = None
    use_feishu_message = surface in ("feishu", "session_route", "main")
    if parsed.get("ok") and use_feishu_message:
        channel_target = resolve_channel_delivery_target(agent_id, session_key_for_agent(agent_id))
        if channel_target and channel_target.get("channel") == "feishu":
            channel_send = gateway_message_send(
                full_prompt,
                channel=channel_target["channel"],
                to=channel_target["to"],
                account_id=channel_target.get("accountId"),
                openclaw_cfg=openclaw_cfg,
                timeout_sec=timeout_sec,
            )
            channel_parsed = channel_send.get("parsed") or {}

    mode = "webchat_sessions_send" if surface == "webchat" else "dual_sessions_send_message"
    spawn_log = runtime_paths()["spawnLog"]
    spawn_log.parent.mkdir(parents=True, exist_ok=True)
    with spawn_log.open("a", encoding="utf-8") as logf:
        logf.write(
            f"\n--- spawn {_now()} issue={issue_id} scheduler={sch['memberId']} "
            f"agent={agent_id} mode={mode} surface={surface} session={session_key} ---\n"
        )
        logf.write(
            json.dumps(
                {
                    "sessions_send": {"invoke": invoke_resp, "parsed": parsed},
                    "surface": surface,
                    "channel_target": channel_target,
                    "channel_send": channel_send,
                },
                ensure_ascii=False,
            )
            + "\n"
        )

    if surface == "webchat":
        channel_ok = True
    elif use_feishu_message and channel_target:
        channel_ok = bool(channel_parsed and channel_parsed.get("ok"))
    else:
        channel_ok = True
    spawn_ok = bool(parsed.get("ok")) and channel_ok

    if spawn_ok:
        out = {
            "ok": True,
            "mode": mode,
            "surface": surface,
            "agentId": agent_id,
            "sessionKey": parsed.get("sessionKey") or session_key,
            "runId": parsed.get("runId"),
            "delivery": {
                "internal": parsed.get("delivery"),
                "channel": channel_parsed,
                "target": channel_target,
            },
            "scheduler": sch,
            "issueId": issue_id,
            "gateway": gw,
            "note": (
                "sessions_send to WebChat dashboard session (Control UI)"
                if surface == "webchat"
                else "sessions_send + feishu message send"
            ),
        }
        append_dispatch_log({**out, "action": "spawn_ok", "promptHead": full_prompt[:240]})
        return out

    error = parsed.get("error") or "sessions_send_failed"
    if parsed.get("ok") and use_feishu_message and channel_target and not channel_ok:
        error = (channel_parsed or {}).get("error") or "channel_message_send_failed"

    err_s = str(error)
    if "agentToAgent" in err_s or "http_404" in err_s or "sessions_send" in err_s or "Tool not available" in err_s:
        cli_agent = normalize_openclaw_agent_id(agent_id, member_id=member_id)
        cli = deliver_via_openclaw_agent_cli(
            cli_agent, full_prompt, openclaw_cfg, issue_id=issue_id
        )
        if cli.get("ok"):
            out = {
                "ok": True,
                "mode": cli.get("mode"),
                "surface": "openclaw_agent_cli",
                "agentId": agent_id,
                "sessionKey": session_key_for_agent(agent_id),
                "scheduler": sch,
                "issueId": issue_id,
                "gateway": gw,
                "delivery": cli,
                "note": "sessions_send failed; fallback openclaw agent CLI",
            }
            append_dispatch_log({**out, "action": "spawn_ok", "promptHead": full_prompt[:240]})
            return out

    out = {
        "ok": False,
        "error": error,
        "mode": mode,
        "surface": surface,
        "agentId": agent_id,
        "sessionKey": session_key,
        "scheduler": sch,
        "issueId": issue_id,
        "gateway": gw,
        "sessions_send": {"invoke": invoke_resp, "parsed": parsed},
        "channel_send": channel_send,
    }
    append_dispatch_log({**out, "action": "spawn_fail", "promptHead": full_prompt[:240]})
    return out


def count_pending_scheduler_spawn() -> list[str]:
    issues_dir = VC / "data" / "issues"
    pending: list[str] = []
    if not issues_dir.is_dir():
        return pending
    for fp in issues_dir.glob("*.json"):
        try:
            row = json.loads(fp.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if is_pending_scheduler(row.get("status", "")):
            pending.append(row.get("id") or fp.stem)
    return pending


spawn_scheduler_async = deliver_scheduler_async
