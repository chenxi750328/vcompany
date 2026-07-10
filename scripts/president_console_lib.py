#!/usr/bin/env python3
"""总裁控制台 · 事件与订单管理（持久化到 JSONL + 内存）。"""
from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from vcompany_paths import VC, bootstrap_deploy_env, data_root

bootstrap_deploy_env()
CFG = VC / "data" / "president-channel-config.json"
_EVENT_DATA = data_root()
EVENTS_LOG = _EVENT_DATA / ".president-events.jsonl"
ORDERS_LOG = _EVENT_DATA / ".president-orders.jsonl"
TZ = timezone.utc  # noqa: F811 isort: skip

_TOOLS = VC / "tools" / "chenfangzhu"
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))


def _load_lines(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    out: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def _load_routes() -> dict:
    if not CFG.is_file():
        return {}
    return json.loads(CFG.read_text(encoding="utf-8")).get("routes", {})


PENDING_CLI = VC / "data" / ".president-openclaw-pending.jsonl"
VP_REPLY_OUTBOX = VC / "data" / "human-vp" / "outbox"
PROMPT_ARCHIVE_DIR = VC / "data" / ".president-dispatch-prompts"
TRACE_ARCHIVE_DIR = VC / "data" / ".president-dispatch-trace"
LAST_DISPATCH = VC / "data" / ".president-dispatch-last.json"
REPLIED_GUARD = VC / "data" / ".president-dispatch-replied.jsonl"
PENDING_LOCK = VC / "data" / ".president-openclaw-pending.lock"
VP_PRESIDENT_TEST_PREFIX = "[VP 代总裁测试] "


@contextmanager
def _pending_file_lock():
    PENDING_LOCK.parent.mkdir(parents=True, exist_ok=True)
    with PENDING_LOCK.open("a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _claim_dispatch_reply(issue_id: str) -> bool:
    """同一 issue 只允许回灌聊天区一次（防并发 poll / 重复 proxy 兜底）。"""
    iid = str(issue_id or "").strip()
    if not iid:
        return True
    REPLIED_GUARD.parent.mkdir(parents=True, exist_ok=True)
    with _pending_file_lock():
        seen: set[str] = set()
        if REPLIED_GUARD.is_file():
            for line in REPLIED_GUARD.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    seen.add(str(json.loads(line).get("issueId") or ""))
                except json.JSONDecodeError:
                    continue
        if iid in seen:
            return False
        with REPLIED_GUARD.open("a", encoding="utf-8") as f:
            f.write(
                json.dumps(
                    {"issueId": iid, "ts": datetime.now(TZ).astimezone().isoformat()},
                    ensure_ascii=False,
                )
                + "\n"
            )
        return True


def _dispatch_reply_claimed(issue_id: str) -> bool:
    iid = str(issue_id or "").strip()
    if not iid or not REPLIED_GUARD.is_file():
        return False
    for line in REPLIED_GUARD.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            if str(json.loads(line).get("issueId") or "") == iid:
                return True
        except json.JSONDecodeError:
            continue
    return False


def _safe_president_issue_id(issue_id: str) -> str:
    iid = str(issue_id or "").strip()
    if not iid.startswith("president-chat-"):
        raise ValueError("invalid issueId")
    if ".." in iid or "/" in iid or "\\" in iid:
        raise ValueError("invalid issueId")
    return iid


def wrap_vp_president_test_message(text: str) -> str:
    """VP 通路探针/代测消息：走总裁台同通道，前缀标明 VP 代总裁测试、非正式口试。"""
    body = (text or "").strip()
    if not body:
        return VP_PRESIDENT_TEST_PREFIX.strip()
    if body.startswith(VP_PRESIDENT_TEST_PREFIX.strip()):
        return body
    return VP_PRESIDENT_TEST_PREFIX + body


def save_president_dispatch_prompt(
    issue_id: str,
    *,
    member_id: str,
    agent_id: str,
    user_text: str,
    enriched_prompt: str,
    session_key: str = "",
    backend: str = "",
    model: str = "",
) -> str:
    """落盘本次投递 OpenClaw 的完整 prompt，供总裁台链接查看。"""
    iid = _safe_president_issue_id(issue_id)
    PROMPT_ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    path = PROMPT_ARCHIVE_DIR / f"{iid}.txt"
    ts = datetime.now(TZ).astimezone().isoformat()
    header = (
        f"issueId: {iid}\n"
        f"ts: {ts}\n"
        f"memberId: {member_id}\n"
        f"agentId: {agent_id}\n"
        f"sessionKey: {session_key or f'agent:{agent_id}:main'}\n"
        f"backend: {backend or 'openclaw_gateway'}\n"
        f"model: {model or '(agent default)'}\n"
        f"chars_user: {len(user_text)}\n"
        f"chars_enriched: {len(enriched_prompt)}\n"
        f"\n===== 总裁原始输入 =====\n\n{user_text.strip()}\n"
        f"\n===== 实际投递 OpenClaw 的 prompt（含 L1/L3 注入）=====\n\n{enriched_prompt.strip()}\n"
    )
    path.write_text(header, encoding="utf-8")
    return str(path.relative_to(VC))


def president_dispatch_prompt_url(issue_id: str) -> str:
    iid = _safe_president_issue_id(issue_id)
    from urllib.parse import quote

    return f"/api/president/dispatch-prompt?issueId={quote(iid)}"


def president_dispatch_trace_url(issue_id: str) -> str:
    iid = _safe_president_issue_id(issue_id)
    from urllib.parse import quote

    return f"/api/president/dispatch-trace?issueId={quote(iid)}"


def _stdout_path_for_issue(issue_id: str) -> Path:
    iid = _safe_president_issue_id(issue_id)
    return VC / "data" / f".president-cli-{iid}.stdout.json"


def extract_openclaw_trace_from_stdout(stdout_path: Path) -> dict:
    if not stdout_path.is_file():
        return {}
    try:
        data = json.loads(stdout_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    meta = data.get("meta") or {}
    agent_meta = meta.get("agentMeta") or {}
    spr = meta.get("systemPromptReport") or {}
    sys_prompt = spr.get("systemPrompt") or {}
    payloads = data.get("payloads") or []
    visible = ""
    if payloads and isinstance(payloads[0], dict):
        visible = str(payloads[0].get("text") or "")
    return {
        "stdoutPath": str(stdout_path.relative_to(VC)),
        "model": f"{agent_meta.get('provider') or ''}/{agent_meta.get('model') or ''}".strip("/"),
        "sessionId": agent_meta.get("sessionId") or "",
        "sessionFile": agent_meta.get("sessionFile") or "",
        "finalPromptText": meta.get("finalPromptText") or meta.get("finalAssistantVisibleText") or "",
        "visibleOutput": visible or meta.get("finalAssistantVisibleText") or "",
        "systemPromptChars": sys_prompt.get("chars") or 0,
        "systemPromptHash": sys_prompt.get("hash") or "",
        "promptTokens": agent_meta.get("promptTokens") or agent_meta.get("usage", {}).get("input"),
        "outputTokens": (agent_meta.get("lastCallUsage") or {}).get("output"),
        "injectedWorkspaceFiles": [
            {
                "name": x.get("name"),
                "path": x.get("path"),
                "injectedChars": x.get("injectedChars"),
            }
            for x in (spr.get("injectedWorkspaceFiles") or [])
            if isinstance(x, dict)
        ],
    }


def save_president_dispatch_trace(issue_id: str, *, stdout_path: str = "") -> dict:
    """CLI/Gateway 跑完后落盘 OpenClaw 运行时 trace（finalPromptText / systemPrompt 等）。"""
    iid = _safe_president_issue_id(issue_id)
    TRACE_ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    vc_path = PROMPT_ARCHIVE_DIR / f"{iid}.txt"
    vc_user = ""
    vc_enriched = ""
    if vc_path.is_file():
        raw = vc_path.read_text(encoding="utf-8")
        if "===== 总裁原始输入 =====" in raw:
            parts = raw.split("===== 总裁原始输入 =====", 1)[1]
            if "===== 实际投递 OpenClaw 的 prompt" in parts:
                vc_user, vc_enriched = parts.split("===== 实际投递 OpenClaw 的 prompt", 1)
                vc_user = vc_user.strip()
                vc_enriched = vc_enriched.split("=====", 1)[-1].strip()
    sp = Path(stdout_path) if stdout_path else _stdout_path_for_issue(iid)
    if not sp.is_absolute():
        sp = VC / sp
    oc = extract_openclaw_trace_from_stdout(sp)
    payload = {
        "schemaVersion": "president-dispatch-trace-v1",
        "issueId": iid,
        "savedAt": datetime.now(TZ).astimezone().isoformat(),
        "layers": {
            "vc": {
                "archivePath": str(vc_path.relative_to(VC)) if vc_path.is_file() else "",
                "userText": vc_user,
                "enrichedPrompt": vc_enriched,
                "editableByVC": [
                    "总裁原文",
                    "L1 build_l1_identity_brief",
                    "L3 build_l3_summary",
                    "president-channel-config 路由",
                ],
            },
            "openclaw": {
                **oc,
                "ownedByOpenClaw": [
                    "systemPrompt + TOOLS schema",
                    "workspace bootstrap (AGENTS/SOUL/TOOLS…)",
                    "session 历史与 inter-session 路由头",
                    "model 路由与 context 压缩",
                ],
            },
        },
    }
    out = TRACE_ARCHIVE_DIR / f"{iid}.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def get_president_dispatch_trace(issue_id: str) -> dict:
    iid = _safe_president_issue_id(issue_id)
    path = TRACE_ARCHIVE_DIR / f"{iid}.json"
    if not path.is_file():
        saved = save_president_dispatch_trace(iid)
        if not saved.get("layers", {}).get("openclaw"):
            return {
                "ok": False,
                "error": "trace_not_found",
                "issueId": iid,
                "hint": "OpenClaw 运行时 trace 在 CLI 异步完成后生成；Gateway-only 投递仅有 VC 层 archive",
                "vcPromptUrl": president_dispatch_prompt_url(iid),
            }
    else:
        saved = json.loads(path.read_text(encoding="utf-8"))
    layers = saved.get("layers") or {}
    vc = layers.get("vc") or {}
    oc = layers.get("openclaw") or {}
    lines = [
        f"issueId: {iid}",
        f"savedAt: {saved.get('savedAt')}",
        "",
        "===== VC 可控层（总裁台 archive）=====",
        f"archive: {vc.get('archivePath') or '—'}",
        "可改: " + " · ".join(vc.get("editableByVC") or []),
        "",
        "--- 总裁原文 ---",
        (vc.get("userText") or "").strip(),
        "",
        "--- VC 注入后 prompt（sessions_send message 主体）---",
        (vc.get("enrichedPrompt") or "").strip(),
        "",
        "===== OpenClaw 运行时层（VC 不直接改）=====",
        f"model: {oc.get('model') or '—'}",
        f"systemPromptChars: {oc.get('systemPromptChars') or 0}",
        f"systemPromptHash: {oc.get('systemPromptHash') or '—'}",
        f"sessionFile: {oc.get('sessionFile') or '—'}",
        f"stdout: {oc.get('stdoutPath') or '—'}",
        "OpenClaw 叠加: " + " · ".join(oc.get("ownedByOpenClaw") or []),
        "",
        "--- finalPromptText（OpenClaw 本 turn 实际送进模型的用户侧文本）---",
        (oc.get("finalPromptText") or "").strip(),
        "",
        "--- visibleOutput（本 turn AG 可见输出）---",
        (oc.get("visibleOutput") or "").strip(),
    ]
    text = "\n".join(lines)
    return {
        "ok": True,
        "issueId": iid,
        "path": str(path.relative_to(VC)) if path.is_file() else "",
        "layers": layers,
        "text": text,
        "viewUrl": president_dispatch_trace_url(iid),
        "vcPromptUrl": president_dispatch_prompt_url(iid),
    }


def get_president_dispatch_prompt(issue_id: str) -> dict:
    iid = _safe_president_issue_id(issue_id)
    path = PROMPT_ARCHIVE_DIR / f"{iid}.txt"
    if not path.is_file():
        return {"ok": False, "error": "prompt_not_found", "issueId": iid}
    text = path.read_text(encoding="utf-8")
    return {
        "ok": True,
        "issueId": iid,
        "path": str(path.relative_to(VC)),
        "chars": len(text),
        "text": text,
        "viewUrl": president_dispatch_prompt_url(iid),
        "traceUrl": president_dispatch_trace_url(iid),
    }


def _order_id_from_issue(issue_id: str) -> str:
    iid = str(issue_id or "").strip()
    return iid.removeprefix("president-chat-")


def president_vp_post_reply(order_id: str, text: str, *, source: str = "ide") -> dict:
    """IDE / VP 回灌总裁台聊天区，并结束在途 pending。"""
    order_id = str(order_id or "").strip()
    body = (text or "").strip()
    if not order_id or not body:
        raise ValueError("empty orderId or reply")

    cfg = json.loads(CFG.read_text(encoding="utf-8")) if CFG.is_file() else {}
    vp_route = (cfg.get("routes") or {}).get("human-vp-cursor") or {}
    label = vp_route.get("label") or "陈小五-VP"
    issue_id = f"president-chat-{order_id}"

    VP_REPLY_OUTBOX.mkdir(parents=True, exist_ok=True)
    receipt = {
        "ts": datetime.now(TZ).astimezone().isoformat(),
        "orderId": order_id,
        "issueId": issue_id,
        "source": source,
        "reply": body[:12000],
    }
    (VP_REPLY_OUTBOX / f"president-reply-{order_id}.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    if not _claim_dispatch_reply(issue_id):
        return {"ok": True, "orderId": order_id, "deduped": True}

    post_message(
        f"【{label}】{body[:8000]}",
        role="vp",
        kind="openclaw_reply",
        author_label=label,
        member_id="human-vp-cursor",
    )

    finished = False
    if PENDING_CLI.is_file():
        remaining: list[str] = []
        for line in PENDING_CLI.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                remaining.append(line)
                continue
            if row.get("issueId") == issue_id and row.get("status") == "running":
                _record_dispatch_complete(row, total_sec=_pending_elapsed_sec(row), ok=True)
                row["status"] = "finished"
                finished = True
                continue
            remaining.append(json.dumps(row, ensure_ascii=False))
        PENDING_CLI.write_text("\n".join(remaining) + ("\n" if remaining else ""), encoding="utf-8")

    try:
        from vp_wake_store import clear_president_wake_pending  # noqa: WPS433

        clear_president_wake_pending(note=f"president_reply:{source}")
    except Exception:
        pass

    return {"ok": True, "orderId": order_id, "issueId": issue_id, "finishedPending": finished}


def _register_president_cli_pending(
    *,
    issue_id: str,
    agent_id: str,
    member_id: str,
    pid: int,
    route: dict,
    stdout_path: str = "",
    prompt_path: str = "",
    mode: str = "",
    session_key: str = "",
    run_id: str = "",
    prompt_chars: int = 0,
) -> None:
    PENDING_CLI.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "ts": datetime.now(TZ).astimezone().isoformat(),
        "issueId": issue_id,
        "agentId": agent_id,
        "memberId": member_id,
        "pid": pid,
        "stdoutPath": stdout_path,
        "promptPath": prompt_path,
        "sessionKey": session_key,
        "runId": run_id,
        "label": route.get("label") or member_id,
        "mode": mode or "openclaw_async",
        "status": "running",
        "promptChars": int(prompt_chars or 0),
    }
    with _pending_file_lock():
        lines: list[str] = []
        if PENDING_CLI.is_file():
            for line in PENDING_CLI.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    lines.append(line)
                    continue
                if row.get("issueId") == issue_id and row.get("status") == "running":
                    continue
                lines.append(json.dumps(row, ensure_ascii=False))
        lines.append(json.dumps(entry, ensure_ascii=False))
        PENDING_CLI.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _stamp_pending_baseline_reply(task_id: str, *, session_key: str, cfg_oc: dict, agent_id: str = "") -> None:
    """记录投递前 session 最后一条 assistant，供 harvest 差分（Gateway / CLI 均适用）。"""
    from scheduler_lib import (  # noqa: WPS433
        fetch_gateway_session_reply,
        resolve_session_transcript_path,
        transcript_line_count,
    )

    if not PENDING_CLI.is_file() or not session_key:
        return
    aid = agent_id or (session_key.split(":")[1] if session_key.startswith("agent:") else "")
    transcript = resolve_session_transcript_path(aid, session_key) if aid else None
    baseline_lines = transcript_line_count(transcript) if transcript else 0
    hist = fetch_gateway_session_reply(session_key, agent_id=aid, openclaw_cfg=cfg_oc)
    baseline = str(hist.get("reply") or "")
    lines: list[str] = []
    updated = False
    for line in PENDING_CLI.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            lines.append(line)
            continue
        if row.get("issueId") == task_id and row.get("status") == "running":
            row["baselineReply"] = baseline
            row["baselineTranscriptLines"] = baseline_lines
            line = json.dumps(row, ensure_ascii=False)
            updated = True
        lines.append(line)
    if updated:
        PENDING_CLI.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def _stamp_gateway_baseline_reply(task_id: str, *, session_key: str, cfg_oc: dict, agent_id: str = "") -> None:
    _stamp_pending_baseline_reply(
        task_id,
        session_key=session_key,
        cfg_oc=cfg_oc,
        agent_id=agent_id,
    )


def _is_cli_async_row(row: dict) -> bool:
    mode = str(row.get("mode") or "")
    return bool(row.get("stdoutPath")) and ("cli" in mode or mode == "openclaw_agent_cli_async")


def _pending_elapsed_sec(row: dict) -> float:
    ts = str(row.get("ts") or "")
    if not ts:
        return 0.0
    try:
        started = datetime.fromisoformat(ts)
        if started.tzinfo is None:
            started = started.replace(tzinfo=TZ)
        return max(0.0, (datetime.now(TZ).astimezone() - started.astimezone()).total_seconds())
    except ValueError:
        return 0.0


def _pending_phase(row: dict, *, pid_alive: bool) -> tuple[str, str, str, int]:
    """phase, phaseLabel, detail, progressPct"""
    elapsed = int(_pending_elapsed_sec(row))
    mode = str(row.get("mode") or "")
    label = str(row.get("label") or row.get("memberId") or "AG")
    harvest_reply = str(row.get("harvestReply") or "")
    if mode == "president_ide_wake":
        pct = min(90, 12 + int(elapsed / 90 * 78))
        detail = f"IDE wake · {label} · {elapsed}s"
        return "ide_wake", "Cursor IDE 处理中…", detail, pct
    if mode == "president_gateway_send":
        pct = min(92, 15 + int(elapsed / 120 * 77))
        detail = f"Gateway sessions_send · {label} · {elapsed}s"
        if harvest_reply and len(harvest_reply) < 400:
            detail += f" · 已见 {len(harvest_reply)} 字，等完整答复…"
        if elapsed > 90:
            return "ag_thinking_slow", "Gateway AG 仍在思考（Pro 长答）", detail, pct
        return "gateway_queued", "Gateway 已接单，AG 处理中…", detail, pct
    if pid_alive:
        pct = min(92, 18 + int(elapsed / 120 * 74))
        detail = f"{label} · OpenClaw Pro · 已等待 {elapsed}s"
        if elapsed > 90:
            return "ag_thinking_slow", "AG 仍在思考（Pro 长答）", detail, pct
        return "ag_thinking", "AG 正在思考…", detail, pct
    if "gateway" in mode:
        pct = min(85, 12 + int(elapsed / 90 * 73))
        detail = f"Gateway 热路径 · {label} · {elapsed}s"
        return "gateway_queued", "Gateway 已接单，AG 处理中…", detail, pct
    pct = min(80, 10 + int(elapsed / 60 * 70))
    return "waiting", "等待 OpenClaw 回执…", f"{label} · {elapsed}s", pct


def _dispatch_timings(row: dict, total_sec: float) -> list[dict]:
    total = max(1, int(total_sec))
    mode = str(row.get("mode") or "")
    if mode == "president_ide_wake":
        return [
            {"label": "IDE wake", "sec": 1},
            {"label": "VP 处理", "sec": max(1, total - 1)},
            {"label": "合计", "sec": total},
        ]
    if mode == "president_gateway_send":
        queue_sec = min(8, max(1, total // 4))
        ag_sec = max(1, total - queue_sec - 1)
        return [
            {"label": "Gateway 投递", "sec": 1},
            {"label": "排队等待", "sec": queue_sec},
            {"label": "AG 响应", "sec": ag_sec},
            {"label": "合计", "sec": total},
        ]
    if "cli" in mode:
        return [
            {"label": "CLI 启动", "sec": min(3, total)},
            {"label": "AG 推理", "sec": max(1, total - min(3, total))},
            {"label": "合计", "sec": total},
        ]
    return [{"label": "合计", "sec": total}]


def _record_dispatch_complete(row: dict, *, total_sec: float, ok: bool = True) -> None:
    issue_id = str(row.get("issueId") or "")
    prompt_view_url = ""
    if issue_id:
        try:
            prompt_view_url = president_dispatch_prompt_url(issue_id)
        except ValueError:
            prompt_view_url = ""
    payload = {
        "ts": datetime.now(TZ).astimezone().isoformat(),
        "issueId": issue_id,
        "taskId": issue_id,
        "memberId": row.get("memberId"),
        "agentId": row.get("agentId"),
        "label": row.get("label"),
        "mode": row.get("mode"),
        "totalSec": int(total_sec),
        "ok": ok,
        "timings": _dispatch_timings(row, total_sec),
        "promptViewUrl": prompt_view_url,
        "promptPath": row.get("promptPath") or "",
    }
    LAST_DISPATCH.parent.mkdir(parents=True, exist_ok=True)
    LAST_DISPATCH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _load_last_dispatch_complete() -> dict | None:
    if not LAST_DISPATCH.is_file():
        return None
    try:
        data = json.loads(LAST_DISPATCH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    return data if isinstance(data, dict) and data.get("issueId") else None


def get_president_dispatch_status(*, harvest: bool = True) -> dict:
    """机读：总裁台在途投递（供进度条轮询）。"""
    if harvest:
        poll_president_openclaw_pending()
    pending_rows: list[dict] = []
    if PENDING_CLI.is_file():
        for line in PENDING_CLI.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if row.get("status") == "running":
                pending_rows.append(row)
    items: list[dict] = []
    for row in pending_rows:
        pid = int(row.get("pid") or 0)
        pid_alive = False
        if pid:
            try:
                os.kill(pid, 0)
                pid_alive = True
            except OSError:
                pid_alive = False
        phase, phase_label, detail, pct = _pending_phase(row, pid_alive=pid_alive)
        issue_id = str(row.get("issueId") or "")
        prompt_view_url = ""
        if issue_id:
            try:
                prompt_view_url = president_dispatch_prompt_url(issue_id)
            except ValueError:
                prompt_view_url = ""
        items.append(
            {
                "issueId": issue_id,
                "taskId": issue_id,
                "memberId": row.get("memberId"),
                "agentId": row.get("agentId"),
                "label": row.get("label"),
                "mode": row.get("mode"),
                "phase": phase,
                "phaseLabel": phase_label,
                "detail": detail,
                "elapsedSec": int(_pending_elapsed_sec(row)),
                "progressPct": pct,
                "pidAlive": pid_alive,
                "promptPath": row.get("promptPath") or "",
                "promptViewUrl": prompt_view_url,
            }
        )
    out: dict = {"hasPending": bool(items), "pending": items, "ts": datetime.now(TZ).astimezone().isoformat()}
    if not items:
        last = _load_last_dispatch_complete()
        if last:
            out["lastCompleted"] = last
    return out


def poll_president_openclaw_pending(*, limit: int = 8) -> list[dict]:
    """收割异步 OpenClaw 回复：Gateway sessions_history 或 CLI stdout。"""
    if not PENDING_CLI.is_file():
        return []
    from scheduler_lib import (  # noqa: WPS433
        fetch_gateway_session_reply,
        normalize_openclaw_runtime_cfg,
        openclaw_cli_response_complete,
        parse_openclaw_cli_response,
        session_key_for_agent,
    )

    with _pending_file_lock():
        return _poll_president_openclaw_pending_locked(limit=limit)


def _poll_president_openclaw_pending_locked(*, limit: int = 8) -> list[dict]:
    if not PENDING_CLI.is_file():
        return []
    from scheduler_lib import (  # noqa: WPS433
        fetch_gateway_session_reply,
        normalize_openclaw_runtime_cfg,
        openclaw_cli_response_complete,
        parse_openclaw_cli_response,
        session_key_for_agent,
    )

    cfg_full = json.loads(CFG.read_text(encoding="utf-8")) if CFG.is_file() else {}
    cfg_oc = normalize_openclaw_runtime_cfg(cfg_full.get("openclaw") or {})
    lines = PENDING_CLI.read_text(encoding="utf-8").splitlines()
    remaining: list[str] = []
    done: list[dict] = []
    handled = 0
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("status") != "running":
            remaining.append(line)
            continue
        if handled >= limit:
            remaining.append(line)
            continue

        mode = str(row.get("mode") or "")
        label = row.get("label") or row.get("memberId") or "AG"
        mid = str(row.get("memberId") or "")
        elapsed = _pending_elapsed_sec(row)

        if mode == "president_ide_wake":
            order_id = _order_id_from_issue(str(row.get("issueId") or ""))
            reply_path = VP_REPLY_OUTBOX / f"president-reply-{order_id}.json"
            reply = ""
            if reply_path.is_file():
                try:
                    payload = json.loads(reply_path.read_text(encoding="utf-8"))
                    reply = str(payload.get("reply") or payload.get("text") or "").strip()
                except json.JSONDecodeError:
                    reply = ""
            route = (cfg_full.get("routes") or {}).get("human-vp-cursor") or {"label": label}
            if reply:
                iid = str(row.get("issueId") or "")
                if _dispatch_reply_claimed(iid):
                    _record_dispatch_complete(row, total_sec=elapsed, ok=True)
                    row["status"] = "finished"
                    done.append(row)
                    handled += 1
                    continue
                if _claim_dispatch_reply(iid):
                    post_message(
                        f"【{label}】{reply[:8000]}",
                        role=_chat_role_for_member("human-vp-cursor", route),
                        kind="openclaw_reply",
                        author_label=label,
                        member_id="human-vp-cursor",
                    )
                _record_dispatch_complete(row, total_sec=elapsed, ok=True)
                row["status"] = "finished"
                done.append(row)
                handled += 1
                continue
            fallback_after = 25
            if elapsed >= fallback_after and not row.get("proxyFallbackStarted"):
                row["proxyFallbackStarted"] = True
                proxy_reply = _president_proxy_fallback(row, cfg_full, cfg_oc)
                iid = str(row.get("issueId") or "")
                if proxy_reply and _claim_dispatch_reply(iid):
                    save_president_dispatch_trace(iid)
                    post_message(
                        f"【{label}·proxy兜底】{proxy_reply[:8000]}",
                        role=_chat_role_for_member("human-vp-cursor", route),
                        kind="openclaw_reply",
                        author_label=label,
                        member_id="human-vp-cursor",
                    )
                    _record_dispatch_complete(row, total_sec=elapsed, ok=True)
                    row["status"] = "finished"
                    done.append(row)
                    handled += 1
                    continue
            if elapsed > 600:
                post_message(
                    f"【{label}】IDE wake 超时未回灌；请 VP 窗口处理后执行 "
                    f"python3 scripts/president-vp-reply.py {order_id} \"摘要\"",
                    role=_chat_role_for_member("human-vp-cursor", route),
                    kind="openclaw_async_done",
                    author_label=label,
                    member_id="human-vp-cursor",
                )
                _record_dispatch_complete(row, total_sec=elapsed, ok=False)
                row["status"] = "finished"
                done.append(row)
                handled += 1
                continue
            remaining.append(json.dumps(row, ensure_ascii=False))
            continue

        if mode == "president_gateway_send":
            sk = str(row.get("sessionKey") or session_key_for_agent(str(row.get("agentId") or "")))
            if elapsed < 8:
                remaining.append(json.dumps(row, ensure_ascii=False))
                continue
            baseline = str(row.get("baselineReply") or "")
            after_line = int(row.get("baselineTranscriptLines") or 0)
            hist = fetch_gateway_session_reply(
                sk,
                agent_id=str(row.get("agentId") or ""),
                openclaw_cfg=cfg_oc,
                baseline="" if after_line else baseline,
                after_transcript_line=after_line,
            )
            reply = str(hist.get("reply") or "").strip()
            route = (cfg_full.get("routes") or {}).get(mid) or {"label": label}
            iid = str(row.get("issueId") or "")
            if _dispatch_reply_claimed(iid):
                _record_dispatch_complete(row, total_sec=elapsed, ok=True)
                row["status"] = "finished"
                done.append(row)
                handled += 1
                continue
            if reply and _gateway_harvest_ready(row, reply, elapsed=elapsed):
                save_president_dispatch_trace(iid)
                if _claim_dispatch_reply(iid):
                    post_message(
                        f"【{label}】{reply[:8000]}",
                        role=_chat_role_for_member(mid, route),
                        kind="openclaw_reply",
                        author_label=label,
                        member_id=mid,
                    )
                _record_dispatch_complete(row, total_sec=elapsed, ok=True)
                row["status"] = "finished"
                done.append(row)
                handled += 1
                continue
            fallback_after = 20 if _gateway_session_broken(row) else 35
            if elapsed >= fallback_after and not reply and not row.get("proxyFallbackStarted"):
                row["proxyFallbackStarted"] = True
                proxy_reply = _president_proxy_fallback(row, cfg_full, cfg_oc)
                if proxy_reply and _claim_dispatch_reply(iid):
                    save_president_dispatch_trace(iid)
                    post_message(
                        f"【{label}·proxy兜底】{proxy_reply[:8000]}",
                        role=_chat_role_for_member(mid, route),
                        kind="openclaw_reply",
                        author_label=label,
                        member_id=mid,
                    )
                    _record_dispatch_complete(row, total_sec=elapsed, ok=True)
                    row["status"] = "finished"
                    row["mode"] = "president_gateway_proxy_fallback"
                    done.append(row)
                    handled += 1
                    continue
                if proxy_reply or _dispatch_reply_claimed(iid):
                    _record_dispatch_complete(row, total_sec=elapsed, ok=bool(proxy_reply or _dispatch_reply_claimed(iid)))
                    row["status"] = "finished"
                    done.append(row)
                    handled += 1
                    continue
            if elapsed > 600:
                post_message(
                    f"【{label}】Gateway 投递超时，回复未捕获；请在 OpenClaw 会话查看",
                    role=_chat_role_for_member(mid, route),
                    kind="openclaw_async_done",
                    author_label=label,
                    member_id=mid,
                )
                _record_dispatch_complete(row, total_sec=elapsed, ok=False)
                row["status"] = "finished"
                done.append(row)
                handled += 1
                continue
            remaining.append(json.dumps(row, ensure_ascii=False))
            continue

        pid = int(row.get("pid") or 0)
        pid_alive = False
        if pid:
            try:
                os.kill(pid, 0)
                pid_alive = True
            except OSError:
                pid_alive = False
        reply = ""
        rel = str(row.get("stdoutPath") or "").strip()
        stdout_complete = False
        cli_async = _is_cli_async_row(row)
        elapsed = _pending_elapsed_sec(row)
        if rel:
            out_path = VC / rel if not rel.startswith("/") else Path(rel)
            if out_path.is_file():
                raw = out_path.read_text(encoding="utf-8", errors="replace").strip()
                stdout_complete = openclaw_cli_response_complete(raw)
                reply = parse_openclaw_cli_response(raw) or ""
        sk = str(row.get("sessionKey") or session_key_for_agent(str(row.get("agentId") or "")))
        baseline = str(row.get("baselineReply") or "")
        if cli_async:
            if not stdout_complete:
                if pid_alive or elapsed < 120:
                    remaining.append(json.dumps(row, ensure_ascii=False))
                    continue
            elif not reply.strip():
                if elapsed < 120:
                    remaining.append(json.dumps(row, ensure_ascii=False))
                    continue
        elif sk and (not reply.strip() or len(reply.strip()) < _min_complete_reply_chars(row)):
            hist = fetch_gateway_session_reply(
                sk,
                agent_id=str(row.get("agentId") or ""),
                openclaw_cfg=cfg_oc,
                baseline=baseline,
            )
            session_reply = str(hist.get("reply") or "").strip()
            if session_reply and session_reply != baseline and len(session_reply) > len(reply.strip()):
                reply = session_reply
        if reply.strip() and _is_meta_only_repeat(reply, row) and sk and not cli_async:
            hist = fetch_gateway_session_reply(
                sk,
                agent_id=str(row.get("agentId") or ""),
                openclaw_cfg=cfg_oc,
                baseline=baseline,
            )
            session_reply = str(hist.get("reply") or "").strip()
            if session_reply != baseline and len(session_reply) >= _min_complete_reply_chars(row):
                reply = session_reply
        if baseline and reply.strip() == baseline.strip():
            if cli_async and not stdout_complete:
                remaining.append(json.dumps(row, ensure_ascii=False))
                continue
            if not cli_async and elapsed < 600:
                remaining.append(json.dumps(row, ensure_ascii=False))
                continue
        if pid_alive and not stdout_complete and len(reply.strip()) < _min_complete_reply_chars(row):
            remaining.append(json.dumps(row, ensure_ascii=False))
            continue
        handled += 1
        iid = str(row.get("issueId") or "")
        if reply.strip():
            route = (cfg_full.get("routes") or {}).get(mid) or {"label": label}
            save_president_dispatch_trace(iid, stdout_path=rel)
            if _claim_dispatch_reply(iid):
                post_message(
                    f"【{label}】{reply.strip()[:8000]}",
                    role=_chat_role_for_member(mid, route),
                    kind="openclaw_reply",
                    author_label=label,
                    member_id=mid,
                )
            _record_dispatch_complete(row, total_sec=_pending_elapsed_sec(row), ok=True)
        else:
            route = (cfg_full.get("routes") or {}).get(mid) or {"label": label}
            post_message(
                f"【{label}】投递已完成，回复未捕获；请在 OpenClaw 会话查看",
                role=_chat_role_for_member(mid, route),
                kind="openclaw_async_done",
                author_label=label,
                member_id=mid,
            )
            _record_dispatch_complete(row, total_sec=_pending_elapsed_sec(row), ok=False)
        row["status"] = "finished"
        done.append(row)
    PENDING_CLI.write_text("\n".join(remaining) + ("\n" if remaining else ""), encoding="utf-8")
    return done


def list_events(limit: int = 100, *, harvest: bool = False) -> list[dict]:
    """合并总裁事件日志 + 简报 journal，按时间正序供聊天区展示。"""
    if harvest:
        poll_president_openclaw_pending()
    routes = _load_routes()
    out: list[dict] = []
    for e in _load_lines(EVENTS_LOG):
        out.append(_normalize_chat_event(e, routes))
    for j in _load_lines(LOG):
        if j.get("type") == "message" and (j.get("text") or "").strip():
            text = j.get("text", "")
            author = j.get("authorLabel") or _parse_author_label_from_text(text)
            out.append(
                {
                    "ts": j.get("ts", ""),
                    "role": j.get("role") or "system",
                    "text": text,
                    "kind": j.get("kind") or "journal",
                    "authorLabel": author,
                    "memberId": j.get("memberId") or "",
                }
            )
    out.sort(key=lambda x: x.get("ts", ""))
    return out[-limit:]


_DISPATCH_STATUS_MARKERS = (
    "已投递 OpenClaw Gateway",
    "已投递 OpenClaw（",
    "点刷新看回复",
    "点刷新收取回复",
    "已异步投递 ·",
    "Cursor proxy 同步回复",
)

_INTERIM_REPLY_MARKERS = (
    "我来读取",
    "让我先",
    "让我读取",
    "正在读取",
    "我先读取",
    "请稍等",
    "Let me read",
    "I'll read",
)


_GATEWAY_BROKEN_MARKERS = (
    "assistant turn failed",
    "[assistant turn failed",
)


def _gateway_session_broken(row: dict) -> bool:
    baseline = str(row.get("baselineReply") or "").lower()
    return any(m in baseline for m in _GATEWAY_BROKEN_MARKERS)


def _read_pending_enriched_prompt(row: dict) -> str:
    rel = str(row.get("promptPath") or "").strip()
    if not rel:
        return ""
    path = VC / rel if not rel.startswith("/") else Path(rel)
    if not path.is_file():
        return ""
    raw = path.read_text(encoding="utf-8", errors="replace")
    marker = "===== 实际投递 OpenClaw 的 prompt（含 L1/L3 注入）====="
    if marker in raw:
        return raw.split(marker, 1)[-1].strip()
    return raw.strip()


def _president_proxy_fallback(row: dict, cfg_full: dict, cfg_oc: dict) -> str:
    """Gateway/CLI 失败时走 18793 同步 proxy（总裁台必须有字）。"""
    from scheduler_lib import _deliver_president_cursor_proxy, normalize_openclaw_runtime_cfg  # noqa: WPS433

    prompt = _read_pending_enriched_prompt(row)
    if not prompt:
        return ""
    cfg_oc = dict(normalize_openclaw_runtime_cfg(cfg_oc))
    cfg_oc["cursor_proxy"] = cfg_full.get("cursor_proxy") or {}
    result = _deliver_president_cursor_proxy(
        prompt=prompt,
        openclaw_cfg=cfg_oc,
        issue_id=str(row.get("issueId") or ""),
        member_id=str(row.get("memberId") or ""),
        agent_id=str(row.get("agentId") or "vp-agent"),
        model="",
    )
    return str(result.get("responseText") or "").strip() if result.get("ok") else ""


def _is_dispatch_status_echo(text: str) -> bool:
    """Gateway/CLI 偶发把投递状态当 assistant 回复 harvest 进来。"""
    t = (text or "").strip()
    if len(t) > 240:
        return False
    return any(m in t for m in _DISPATCH_STATUS_MARKERS)


def _is_interim_openclaw_reply(text: str) -> bool:
    t = (text or "").strip()
    if len(t) > 500:
        return False
    head = t[:160]
    return any(m in head for m in _INTERIM_REPLY_MARKERS)


def _is_meta_only_repeat(text: str, row: dict) -> bool:
    """AG 声称已复述全文但正文过短（常见于「上次信息丢失了，请你复述」）。"""
    t = (text or "").strip()
    if len(t) >= _min_complete_reply_chars(row):
        return False
    markers = (
        "以上内容已全部覆盖",
        "以上是完整复述",
        "已在上一条消息",
        "无需重复",
        "内容已全部覆盖",
    )
    return any(m in t for m in markers)


def _min_complete_reply_chars(row: dict) -> int:
    prompt_chars = int(row.get("promptChars") or 0)
    if prompt_chars >= 800 or "十一问" in str(row.get("promptPath") or ""):
        return 500
    if prompt_chars >= 300:
        return 280
    return 120


def _gateway_harvest_ready(row: dict, reply: str, *, elapsed: float) -> bool:
    reply = (reply or "").strip()
    if not reply or elapsed < 8:
        return False
    if _is_dispatch_status_echo(reply):
        return False
    baseline = str(row.get("baselineReply") or "").strip()
    if baseline and reply == baseline:
        return False
    min_chars = _min_complete_reply_chars(row)
    prev = str(row.get("harvestReply") or "")
    if reply != prev:
        row["harvestReply"] = reply
        row["harvestReplySince"] = datetime.now(TZ).astimezone().isoformat()
        return False
    since_raw = str(row.get("harvestReplySince") or row.get("ts") or "")
    try:
        since = datetime.fromisoformat(since_raw)
        if since.tzinfo is None:
            since = since.replace(tzinfo=TZ)
        stable_sec = (datetime.now(TZ).astimezone() - since.astimezone()).total_seconds()
    except ValueError:
        stable_sec = 0.0
    if _is_interim_openclaw_reply(reply) and len(reply) < min_chars:
        return stable_sec >= 45 and elapsed >= 50
    if len(reply) >= min_chars:
        return stable_sec >= 12
    return stable_sec >= 25 and elapsed >= 35


def _normalize_chat_event(e: dict, routes: dict) -> dict:
    kind = e.get("kind") or ""
    if kind in ("president_message", "president_order"):
        disp = e.get("dispatch") or {}
        mid = e.get("targetMemberId") or ""
        label = (routes.get(mid) or {}).get("label") or mid
        ok = e.get("status") != "error" and disp.get("ok", True) is not False
        prefix = "【总裁令】" if kind == "president_order" else ""
        body = e.get("message", "")
        meta_parts = []
        if disp.get("taskId"):
            meta_parts.append(f"任务 {disp['taskId']}")
        if disp.get("mode"):
            meta_parts.append(str(disp.get("mode")))
        if disp.get("note"):
            meta_parts.append(str(disp.get("note")))
        elif disp.get("error"):
            meta_parts.append(f"失败：{disp['error']}")
        elif not ok:
            meta_parts.append("投递失败")
        return {
            "ts": e.get("ts", ""),
            "role": "president",
            "text": f"{prefix}{body}".strip(),
            "meta": " · ".join(meta_parts) if meta_parts else "",
            "status": "ok" if ok else "err",
            "kind": kind,
            "taskId": e.get("taskId") or disp.get("taskId") or "",
            "dispatch": disp,
        }
    if e.get("text"):
        return {"ts": e.get("ts", ""), "role": e.get("role") or "system", "text": e["text"], "kind": kind}
    if e.get("message"):
        return {"ts": e.get("ts", ""), "role": "president", "text": e["message"], "kind": kind}
    return {"ts": e.get("ts", ""), "role": "system", "text": str(e)[:300], "kind": kind}


def list_orders() -> list[dict]:
    orders = _load_lines(ORDERS_LOG)
    orders.sort(key=lambda e: e.get("ts", ""), reverse=True)
    return orders


def _chat_role_for_member(member_id: str, route: dict) -> str:
    if member_id.startswith("human-vp") or member_id == "human-vp":
        return "vp"
    if member_id == "ag-chenfangsi":
        return "syseng"
    if member_id == "ag-chenfangxian":
        return "arch"
    if member_id == "ag-chenfangduan":
        return "syseng-peer"
    if member_id == "ag-claude-agent":
        return "qa"
    org = (route or {}).get("orgRole") or ""
    if org == "arch":
        return "arch"
    if org == "syseng":
        return "syseng"
    if org == "qa":
        return "qa"
    return "assistant"


def _author_label_for_member(member_id: str, route: dict) -> str:
    if route.get("label"):
        return str(route["label"])
    mid = (member_id or "").strip()
    labels = {
        "ag-chenfangxian": "陈方弦",
        "ag-chenfangduan": "陈方端",
        "ag-claude-agent": "陈正孤",
        "ag-chenfangsi": "陈方思",
        "human-vp-cursor": "陈小五-VP",
    }
    return labels.get(mid, mid or "AG")


def _parse_author_label_from_text(text: str) -> str:
    t = (text or "").strip()
    if t.startswith("【") and "】" in t[:40]:
        return t[1 : t.index("】")]
    return ""


def _fetch_queue_entry(task_id: str) -> dict | None:
    path = VC / "data" / ".pm-dispatch-queue.jsonl"
    if not path.is_file():
        return None
    for line in reversed(path.read_text(encoding="utf-8").splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if entry.get("taskId") == task_id:
            return entry
    return None


def _extract_openclaw_reply_text(delivery_row: dict) -> str:
    delivery = delivery_row.get("delivery") or {}
    inner = delivery.get("delivery") if isinstance(delivery.get("delivery"), dict) else delivery
    for key in ("responseText", "responseHead", "text", "response"):
        val = (inner or {}).get(key) or delivery.get(key)
        if val:
            s = str(val).strip()
            if s and not _is_meta_dispatch_reply(s):
                return s
    return ""


def _is_meta_dispatch_reply(text: str) -> bool:
    """投递回执/占位文案，不是 AG 正文答复。"""
    t = (text or "").strip()
    if not t:
        return True
    if len(t) > 400:
        return False
    meta_markers = (
        "已投递 OpenClaw",
        "点刷新看回复",
        "点刷新收取回复",
        "已收到回复（见聊天区）",
        "message accepted",
        "sessions_send",
        "Gateway 热路径",
    )
    return any(m in t for m in meta_markers)


def _post_openclaw_reply(*, route: dict, member_id: str, text: str) -> None:
    body = (text or "").strip()
    if not body:
        return
    label = _author_label_for_member(member_id, route)
    role = _chat_role_for_member(member_id, route)
    prefix = f"【{label}】"
    msg = body if body.startswith(prefix) else f"{prefix}{body[:1200]}"
    post_message(msg, role=role, kind="openclaw_reply", author_label=label, member_id=member_id)


def _deliver_openclaw_same_as_dispatch(
    *,
    entry: dict,
    route: dict,
    member_id: str,
    task_id: str,
    openclaw_cfg: dict,
) -> dict:
    """总裁台排水：与 pm_openclaw_wake / deliver_scheduler_async 同一路，非旁路。"""
    _SCRIPTS = VC / "scripts"
    if str(_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS))
    from scheduler_lib import deliver_scheduler_async  # noqa: WPS433

    agent_id = str(entry.get("openclawAgentId") or route.get("openclawAgentId") or "")
    prompt = (entry.get("prompt") or "").strip()
    if not agent_id or not prompt:
        return {
            "ok": False,
            "route": "openclaw_dispatch",
            "error": "empty_agent_or_prompt",
            "note": "队列条目缺 agentId/prompt",
        }
    result = deliver_scheduler_async(
        prompt,
        openclaw_cfg,
        issue_id=task_id,
        agent_id=agent_id,
        member_id=member_id,
    )
    if not result.get("ok"):
        return {
            "ok": False,
            "route": "openclaw_dispatch",
            "error": result.get("error") or "deliver_failed",
            "delivery": result,
            "note": f"OpenClaw 投递失败：{result.get('error') or '见调度日志'}",
        }
    reply = _extract_openclaw_reply_text({"delivery": result})
    _post_openclaw_reply(route=route, member_id=member_id, text=reply)
    return {
        "ok": True,
        "route": result.get("mode") or result.get("surface") or "openclaw_dispatch",
        "delivery": result,
        "note": "已收到回复（见聊天区）" if reply else "已投递 OpenClaw（回复待刷新）",
    }


def _president_sync_openclaw_reply(
    *,
    agent_id: str,
    prompt: str,
    member_id: str,
    route: dict,
    task_id: str,
    openclaw_cfg: dict,
    queue_entry: dict | None = None,
) -> dict:
    """总裁台同步：走 deliver_scheduler_async（与调度器同链，含 A2A→CLI 降级）。"""
    entry = queue_entry or {
        "openclawAgentId": agent_id,
        "prompt": prompt,
        "memberId": member_id,
        "taskId": task_id,
    }
    return _deliver_openclaw_same_as_dispatch(
        entry=entry,
        route=route,
        member_id=member_id,
        task_id=task_id,
        openclaw_cfg=openclaw_cfg,
    )


def _dispatch_bridge_inbox(route: dict, text: str, *, member_id: str, as_order: bool) -> dict:
    from bridge_enqueue import enqueue  # noqa: WPS433

    prefix = route.get("orderPrefix") or ""
    cfg = json.loads(CFG.read_text(encoding="utf-8")) if CFG.is_file() else {}
    if as_order:
        op = cfg.get("orderPrefix", "【总裁令·")
        text = f"{op}{member_id}】{text}"

    persona_map = {
        "ag-chenfangzhu": "陈方弦",
        "ag-gemini": "陈方无",
        "ag-chenfangsi": "陈方思",
    }
    return enqueue(
        route["bridgeRoot"],
        prompt=text,
        persona=persona_map.get(member_id, member_id),
        task_type=route.get("defaultTaskType", "routine"),
        created_by="human-ceo" if as_order else f"president:{member_id}",
    )


def _dispatch_openclaw(
    route: dict,
    text: str,
    *,
    member_id: str,
    order_id: str,
    backend_id: str = "",
    model_id: str = "",
) -> dict:
    """总裁台 → OpenClaw 成员：Gateway / CLI / proxy；投递前修复坏 session。"""
    _SCRIPTS = VC / "scripts"
    if str(_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS))
    from ag_readiness_lib import check_openclaw_member_ready, president_dispatch_hint  # noqa: WPS433
    from openclaw_session_lib import check_agent_main_session, reset_agent_main_session  # noqa: WPS433
    from president_dispatch_options_lib import dispatch_options_for_member  # noqa: WPS433
    from scheduler_lib import deliver_president_openclaw, normalize_openclaw_runtime_cfg, session_key_for_agent  # noqa: WPS433
    from task_packet_lib import enrich_president_prompt  # noqa: WPS433

    ready = check_openclaw_member_ready(member_id, prompt=text)
    if not ready.get("ok"):
        hint = president_dispatch_hint(ready)
        return {
            "ok": False,
            "route": "openclaw_blocked",
            "error": ready.get("reason"),
            "readiness": ready,
            "note": hint,
        }

    cfg_full = json.loads(CFG.read_text(encoding="utf-8")) if CFG.is_file() else {}
    cfg_oc = normalize_openclaw_runtime_cfg(cfg_full.get("openclaw") or {})
    cfg_oc["cursor_proxy"] = cfg_full.get("cursor_proxy") or {}
    agent_id = str(route.get("openclawAgentId") or ready.get("openclawAgentId") or "")
    opts = dispatch_options_for_member(member_id, route)
    backend = (backend_id or opts.get("defaults", {}).get("backendId") or "openclaw_gateway").strip()
    model = (model_id or opts.get("defaults", {}).get("modelId") or "").strip()

    sess = check_agent_main_session(agent_id)
    if not sess.get("ok"):
        reset_agent_main_session(agent_id, reason=str(sess.get("reason") or "broken_session"))

    task_id = f"president-chat-{order_id}"
    enriched = enrich_president_prompt(text, member_id=member_id)
    session_key = session_key_for_agent(agent_id)
    prompt_path = save_president_dispatch_prompt(
        task_id,
        member_id=member_id,
        agent_id=agent_id,
        user_text=text,
        enriched_prompt=enriched,
        session_key=session_key,
        backend=backend,
        model=model,
    )

    result = deliver_president_openclaw(
        agent_id=agent_id,
        member_id=member_id,
        prompt=enriched,
        openclaw_cfg=cfg_oc,
        issue_id=task_id,
        async_mode=True,
        backend=backend,
        model=model,
    )
    if not result.get("ok"):
        result["note"] = result.get("error") or result.get("note") or "派发失败"
        return result

    if result.get("mode") == "president_cursor_proxy":
        reply = str(result.get("responseText") or "").strip()
        if reply and _claim_dispatch_reply(task_id):
            _post_openclaw_reply(route=route, member_id=member_id, text=reply)
        result["memberId"] = member_id
        result["taskId"] = task_id
        result["promptPath"] = prompt_path
        result["promptViewUrl"] = president_dispatch_prompt_url(task_id)
        result["backend"] = backend
        result["model"] = model
        result["status"] = "completed"
        return result

    _register_president_cli_pending(
        issue_id=task_id,
        agent_id=agent_id,
        member_id=member_id,
        pid=int(result.get("pid") or 0),
        route=route,
        stdout_path=str(result.get("stdoutPath") or ""),
        prompt_path=prompt_path,
        mode=str(result.get("mode") or result.get("surface") or ""),
        session_key=str(result.get("sessionKey") or session_key),
        run_id=str(result.get("runId") or ""),
        prompt_chars=len(enriched),
    )

    if result.get("mode") == "president_gateway_send" and PENDING_CLI.is_file():
        _stamp_pending_baseline_reply(
            task_id,
            session_key=str(result.get("sessionKey") or session_key),
            cfg_oc=cfg_oc,
            agent_id=agent_id,
        )
    elif result.get("mode") == "openclaw_agent_cli_async" and PENDING_CLI.is_file():
        _stamp_pending_baseline_reply(
            task_id,
            session_key=str(result.get("sessionKey") or session_key),
            cfg_oc=cfg_oc,
            agent_id=agent_id,
        )

    reply = (result.get("delivery") or {}).get("responseText") or result.get("responseText") or ""
    if reply.strip() and result.get("mode") != "openclaw_agent_cli_async":
        _post_openclaw_reply(route=route, member_id=member_id, text=reply)

    result["memberId"] = member_id
    result["taskId"] = task_id
    result["promptPath"] = prompt_path
    result["promptViewUrl"] = president_dispatch_prompt_url(task_id)
    result["backend"] = backend
    result["model"] = model
    result["status"] = "submitted"
    if result.get("mode") == "president_gateway_send":
        result.setdefault("note", "已投递 OpenClaw Gateway（sessions_send），点刷新看回复")
    else:
        result.setdefault("note", "已投递 OpenClaw（Gateway 热路径），点刷新看回复")
    return result


def _try_cursor_proxy(text: str, cfg: dict) -> dict:
    """尝试 18793 cursor_proxy 即时回复；失败则仅 wake。"""
    import urllib.error
    import urllib.request

    proxy = cfg.get("cursor_proxy") or {}
    base = str(proxy.get("base_url") or "").rstrip("/")
    if not base:
        return {"ok": False, "skipped": True, "reason": "no_cursor_proxy"}
    model = proxy.get("model") or "composer-2-fast"
    timeout = int(proxy.get("timeout_sec") or 35)
    body = json.dumps(
        {
            "model": model,
            "messages": [{"role": "user", "content": text[:2000]}],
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
            if reply:
                post_message(f"【VP·proxy】{reply[:800]}", role="assistant", kind="vp_proxy")
                return {"ok": True, "route": "cursor_proxy", "replyHead": reply[:200]}
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as e:
        return {"ok": False, "route": "cursor_proxy", "error": str(e)}
    return {"ok": False, "route": "cursor_proxy", "error": "empty_reply"}


def _resolve_vp_president_backend(backend_id: str, *, member_id: str = "") -> str:
    """VP 总裁台：Gateway/误选 ide_wake 一律走 proxy 同步；ide_wake 仅 human-vp-ide。"""
    backend = (backend_id or "").strip()
    mid = (member_id or "").strip()
    if backend == "ide_wake" and mid != "human-vp-ide":
        return "cursor_proxy"
    if backend == "ide_wake":
        return "ide_wake"
    if backend == "openclaw_cli":
        return "openclaw_cli"
    if backend in ("openclaw_gateway", ""):
        return "cursor_proxy"
    return backend or "cursor_proxy"


def _dispatch_vp_reliable(
    route: dict,
    text: str,
    *,
    member_id: str,
    order_id: str,
    backend_id: str = "",
    model_id: str = "",
    as_order: bool = False,
) -> dict:
    """VP 总裁台：ide_wake | proxy 同步（默认）| CLI。"""
    backend = _resolve_vp_president_backend(backend_id, member_id=member_id)
    if backend == "ide_wake":
        return _dispatch_vp_cursor(text, order_id=order_id, as_order=as_order)
    result = _dispatch_openclaw(
        route,
        text,
        member_id=member_id,
        order_id=order_id,
        backend_id=backend,
        model_id=model_id,
    )
    if backend == "cursor_proxy" and not result.get("ok"):
        err = result.get("note") or result.get("error") or "proxy 失败"
        result["note"] = f"{err}；请确认 18793 在跑后重试"
    elif (backend_id or "").strip() == "openclaw_gateway":
        note = str(result.get("note") or "")
        result["note"] = (note + " · Gateway 已改走 Proxy 同步").strip(" ·")
    return result


def _write_president_vp_ide_wake(text: str, *, order_id: str, as_order: bool) -> str:
    """总裁台 → VP IDE 后端：写 wake 供 hook/LOOP 消费。返回 taskId。"""
    from vp_wake_store import write_wake  # noqa: WPS433

    task_id = f"president-chat-{order_id}"
    write_wake(
        {
            "ts": datetime.now(TZ).astimezone().isoformat(),
            "reason": "president_order" if as_order else "president_message",
            "action": "president_chat",
            "escalate": True,
            "orderId": order_id,
            "president": {"orderId": order_id, "message": text[:500]},
            "instruction": (
                f"{text[:2000]}\n\n"
                f"【回灌总裁台】答完后执行：\n"
                f"python3 scripts/president-vp-reply.py {order_id} \"≤15句摘要\""
            ),
            "message": text[:500],
        },
        feishu=False,
    )
    return task_id


def _dispatch_vp_cursor(text: str, *, order_id: str, as_order: bool) -> dict:
    """VP：IDE wake（主）+ OpenClaw Gateway（辅）；IDE 回灌见 president-vp-reply.py。"""
    cfg = json.loads(CFG.read_text(encoding="utf-8")) if CFG.is_file() else {}
    vp_route = (cfg.get("routes") or {}).get("human-vp-cursor") or {}
    task_id = _write_president_vp_ide_wake(text, order_id=order_id, as_order=as_order)

    _register_president_cli_pending(
        issue_id=task_id,
        agent_id="vp-agent",
        member_id="human-vp",
        pid=0,
        route=vp_route,
        prompt_path=save_president_dispatch_prompt(
            task_id,
            member_id="human-vp",
            agent_id="vp-agent",
            user_text=text,
            enriched_prompt=text,
            session_key="agent:vp-agent:main",
            backend="ide_wake",
            model="",
        ),
        mode="president_ide_wake",
        prompt_chars=len(text),
    )

    return {
        "ok": True,
        "route": "president_ide_wake",
        "taskId": task_id,
        "memberId": "human-vp-cursor",
        "mode": "president_ide_wake",
        "note": "已写 IDE wake；VP 窗口处理后自动/脚本回灌总裁台",
    }


def president_submit(
    text: str,
    *,
    as_order: bool = False,
    title: str | None = None,
    target_member_id: str | None = None,
    dispatch_backend: str | None = None,
    dispatch_model: str | None = None,
) -> dict:
    """总裁台发送：按 president-channel-config 路由到 OpenClaw 或文件桥 inbox。"""
    text = (text or "").strip()
    if not text:
        raise ValueError("empty message")

    cfg = json.loads(CFG.read_text(encoding="utf-8")) if CFG.is_file() else {}
    member_id = target_member_id or cfg.get("defaultMemberId", "human-vp-cursor")
    routes = cfg.get("routes", {})
    route = routes.get(member_id, {})
    kind = route.get("kind", "openclaw_agent")

    now = datetime.now(TZ).astimezone().isoformat()
    order_id = f"order-{datetime.now().strftime('%Y%m%d-%H%M%S')}"

    dispatch_result: dict = {"route": kind}
    if kind == "bridge_inbox":
        dispatch_result = _dispatch_bridge_inbox(route, text, member_id=member_id, as_order=as_order)
    elif kind == "openclaw_agent":
        dispatch_result = _dispatch_openclaw(
            route,
            text,
            member_id=member_id,
            order_id=order_id,
            backend_id=dispatch_backend or "",
            model_id=dispatch_model or "",
        )
    elif kind in ("cursor_openclaw", "cursor_wake", "cursor_dual"):
        dispatch_result = _dispatch_vp_reliable(
            route,
            text,
            member_id=member_id,
            order_id=order_id,
            backend_id=dispatch_backend or "",
            model_id=dispatch_model or "",
            as_order=as_order,
        )
    else:
        dispatch_result = {"ok": False, "error": f"unknown route kind: {kind}"}

    dispatch_ok = dispatch_result.get("ok") is True

    event = {
        "ts": now,
        "kind": "president_order" if as_order else "president_message",
        "orderId": order_id,
        "targetMemberId": member_id,
        "targetAgentId": route.get("openclawAgentId") or member_id,
        "channel": kind,
        "message": text[:500],
        "title": title or "",
        "status": "submitted" if dispatch_ok else "error",
        "dispatch": dispatch_result,
    }
    if dispatch_result.get("taskId"):
        event["taskId"] = dispatch_result["taskId"]
    if dispatch_result.get("artifact", {}).get("taskId"):
        event["taskId"] = dispatch_result["artifact"]["taskId"]
    if dispatch_result.get("inboxPath"):
        event["inboxPath"] = dispatch_result["inboxPath"]

    EVENTS_LOG.parent.mkdir(parents=True, exist_ok=True)
    ORDERS_LOG.parent.mkdir(parents=True, exist_ok=True)
    with EVENTS_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")
    if as_order:
        with ORDERS_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps({**event, "kind": "order"}, ensure_ascii=False) + "\n")

    user_message = dispatch_result.get("note") or dispatch_result.get("error") or ""
    if dispatch_ok:
        post_message(
            f"→ {route.get('label', member_id)}：{text[:500]}",
            role="president",
            kind="dispatch",
        )
        if user_message and dispatch_result.get("mode") not in (
            "openclaw_agent_cli_async",
            "president_cursor_proxy",
            "president_gateway_send",
        ):
            post_message(user_message, role="system", kind="dispatch_status")
    if dispatch_result.get("taskId") or dispatch_result.get("artifact", {}).get("taskId"):
        tid = dispatch_result.get("taskId") or dispatch_result["artifact"]["taskId"]
        mode = dispatch_result.get("mode")
        sync_proxy = mode == "president_cursor_proxy" and dispatch_result.get("status") == "completed"
        if sync_proxy:
            post_message("【同步回复】陈小五-VP 已作答", role="system", kind="dispatch_status")
        elif mode in (
            "openclaw_agent_cli_async",
            "president_gateway_send",
            "president_ide_wake",
        ):
            post_message(f"已异步投递 · {tid} · 点刷新收取回复", role="system", kind="dispatch_queued")
        elif mode == "president_cursor_proxy":
            post_message(f"已异步投递 · {tid} · 点刷新收取回复", role="system", kind="dispatch_queued")
        elif dispatch_result.get("inboxPath"):
            post_message(
                f"【已入队·{tid}】{dispatch_result.get('inboxPath') or 'OpenClaw/文件桥'}",
                role="system",
                kind="bridge_enqueue",
            )

    return {
        "ok": dispatch_ok,
        "orderId": order_id,
        "event": event,
        "userMessage": user_message,
        **dispatch_result,
    }


# ── Journal helpers (used by president_todos_lib) ──────────────────────────

LOG = data_root() / ".president-journal.jsonl"
LOG.parent.mkdir(parents=True, exist_ok=True)


def _now_iso() -> str:
    return datetime.now(TZ).astimezone().isoformat()


def _append(data: dict) -> None:
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(data, ensure_ascii=False) + "\n")


def post_message(
    text: str,
    *,
    role: str = "",
    kind: str = "",
    author_label: str = "",
    member_id: str = "",
) -> None:
    _append(
        {
            "ts": _now_iso(),
            "type": "message",
            "text": text,
            "role": role,
            "kind": kind,
            "authorLabel": author_label,
            "memberId": member_id,
        }
    )


def update_order(order_id: str, status: str, note: str = "") -> dict:
    orders = _load_lines(ORDERS_LOG)
    for o in orders:
        if o.get("orderId") == order_id:
            o["status"] = status
            o["note"] = note or o.get("note", "")
            o["updated"] = _now_iso()
            break
    ORDERS_LOG.write_text(
        "\n".join(json.dumps(o, ensure_ascii=False) for o in orders) + "\n",
        encoding="utf-8",
    )
    return {"ok": True, "orderId": order_id, "status": status}
