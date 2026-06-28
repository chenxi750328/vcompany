#!/usr/bin/env python3
"""陈方思/陈方柱桥接自闭环：.bridge-wake.json → sessionStart 注入 + stop 续作。"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
_VC_SCRIPTS = Path("/home/cx/vcompany/scripts")
for _p in (_SCRIPTS, _VC_SCRIPTS):
    if _p.is_dir() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from bridge_wake_store import (  # noqa: E402
    BRIDGE_CHANNELS,
    archive_consumed,
    load_wake,
    mark_consumed,
    save_json_atomic,
    wake_path,
    write_wake,
)

VC = Path("/home/cx/vcompany")
FOCUS = VC / "data" / ".bridge-ide-focus.json"
CONFIG = VC / "data" / "vp-bridge-config.json"
LOG = VC / "data" / "bridge-cursor-hook.log"
DEEP_TYPES = {
    "deep_review",
    "debate",
    "互搏",
    "market_insight",
    "syseng_inspection",
    "bridge_health",
    "interview",
    "role_interview",
    "meeting",
    "quad-sync",
    "turn",
}
IDE_LIGHT_TYPES = {"auto", "heartbeat"}
BRIDGE_TASK_TYPES = DEEP_TYPES | IDE_LIGHT_TYPES
MAX_STOP_FOLLOWUPS = int(os.environ.get("BRIDGE_HOOK_MAX_FOLLOWUPS", "5"))
STALE_WAKE_MIN = 45


def load_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def load_bridge_config() -> dict:
    return load_json(CONFIG) or {"channels": {}}


def channel_root(ch_id: str) -> Path | None:
    ch = (load_bridge_config().get("channels") or {}).get(ch_id)
    if not ch:
        return None
    rel = ch.get("bridgeRoot", "")
    return Path(rel) if os.path.isabs(rel) else VC / rel


def extract_workspace_roots(payload: dict) -> list[str]:
    roots: list[str] = []
    for key in (
        "workspace_roots",
        "workspaceRoots",
        "workspace_root",
        "workspaceRoot",
        "rootPath",
        "projectPath",
        "cwd",
    ):
        val = payload.get(key)
        if isinstance(val, list):
            roots.extend(str(x) for x in val if x)
        elif isinstance(val, str) and val.strip():
            roots.append(val.strip())
    out: list[str] = []
    for r in roots:
        try:
            out.append(str(Path(r).resolve()))
        except OSError:
            out.append(r)
    return out


def is_vcompany_workspace(payload: dict) -> bool:
    for r in extract_workspace_roots(payload):
        if r == str(VC) or r.startswith(str(VC) + os.sep):
            return True
    return False


def load_focus() -> str | None:
    data = load_json(FOCUS)
    ch = (data or {}).get("channel")
    return ch if ch in BRIDGE_CHANNELS else None


def save_focus(channel: str, *, source: str) -> None:
    save_json_atomic(
        FOCUS,
        {"channel": channel, "ts": datetime.now().astimezone().isoformat(), "source": source},
    )


def list_pending(channel: str) -> list[tuple[Path, dict]]:
    root = channel_root(channel)
    if not root:
        return []
    pending: list[tuple[Path, dict]] = []
    for sub in ("processing", "inbox"):
        d = root / sub
        if not d.is_dir():
            continue
        for tf in sorted(d.glob("*.json")):
            try:
                task = json.loads(tf.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            tid = task.get("id") or tf.stem
            from interview_gate_lib import is_interview_task, task_still_pending  # noqa: E402

            if not task_still_pending(root, task, tid, channel=channel):
                continue
            ttype = task.get("taskType", "routine")
            if sub == "inbox" and ttype not in BRIDGE_TASK_TYPES and not is_interview_task(task):
                continue
            pending.append((tf, task))
    return pending


def channels_with_pending() -> list[str]:
    out: list[str] = []
    for ch in BRIDGE_CHANNELS:
        if list_pending(ch):
            out.append(ch)
    return out


def channel_from_workspace_roots(roots: list[str]) -> str | None:
    """工作区多根目录含 data/<channel> 时自动识别身份（无需人工 focus）。"""
    for r in roots:
        for ch in BRIDGE_CHANNELS:
            marker = f"/data/{ch}"
            if r.endswith(marker) or r.rstrip("/").endswith(f"/{ch}"):
                return ch
    return None


def resolve_channel(payload: dict) -> str | None:
    roots = extract_workspace_roots(payload)
    from_ws = channel_from_workspace_roots(roots)
    if from_ws:
        return from_ws

    env_ch = (payload.get("env") or {}).get("BRIDGE_CHANNEL") or os.environ.get("BRIDGE_CHANNEL")
    if env_ch in BRIDGE_CHANNELS:
        return env_ch

    focus = load_focus()
    if focus:
        return focus

    pending_chs = channels_with_pending()
    if len(pending_chs) == 1:
        return pending_chs[0]

    # 多通道积压：取 processing 最旧文件所在通道
    oldest: tuple[str, Path] | None = None
    for ch in BRIDGE_CHANNELS:
        for tf, _ in list_pending(ch):
            if tf.parent.name != "processing":
                continue
            if oldest is None or tf.stat().st_mtime < oldest[1].stat().st_mtime:
                oldest = (ch, tf)
    if oldest:
        return oldest[0]
    if pending_chs:
        return pending_chs[0]
    return None


def wake_age_minutes(wake: dict) -> float | None:
    ts = wake.get("ts")
    if not ts:
        return None
    try:
        return (datetime.now().astimezone() - datetime.fromisoformat(ts)).total_seconds() / 60
    except ValueError:
        return None


def maybe_expire_wake(channel: str, wake: dict | None) -> dict | None:
    if not wake or (wake.get("cursor") or {}).get("consumed"):
        return wake
    age = wake_age_minutes(wake)
    if age is not None and age >= STALE_WAKE_MIN:
        mark_consumed(channel, note=f"stale_{age:.0f}min")
        archive_consumed(channel)
        return None
    return wake


def sync_wake(channel: str) -> dict | None:
    wake = load_wake(channel)
    pending = list_pending(channel)
    if not pending:
        if wake and not (wake.get("cursor") or {}).get("consumed"):
            mark_consumed(channel, note="no_pending")
        archive_consumed(channel)
        return None

    tf, task = pending[0]
    tid = task.get("id") or tf.stem
    if wake and wake.get("taskId") == tid and not (wake.get("cursor") or {}).get("consumed"):
        return maybe_expire_wake(channel, wake)

    write_wake(channel, task, str(tf), reason="hook_sync")
    return load_wake(channel)


def persona_label(channel: str) -> str:
    return {"chenfangsi": "陈方思", "chenfangzhu": "陈方柱"}.get(channel, channel)


def build_context(channel: str, pending: list[tuple[Path, dict]], wake: dict | None) -> str:
    label = persona_label(channel)
    lines = [
        f"[桥接自闭环·{label}]",
        f"通道：{channel} · 哨兵：AGENT_LOOP_WAKE_{channel}",
        "",
        "【纪律】无需等用户下令。按 AGENTS.md 立即处理下列任务：",
        "1. 读 processing/（优先）或 inbox/ 任务 JSON",
        "2. 执行 prompt 要求，写 outbox/<id>.json（status=done|error）",
        "3. mv processing/<id>.json → done/",
        "4. 若还有积压，继续下一单直至清空",
        "",
    ]
    if wake:
        lines.append(f"唤醒：{wake.get('reason')} · taskId={wake.get('taskId')} · ts={wake.get('ts')}")
        lines.append("")
    for i, (tf, task) in enumerate(pending[:5], 1):
        tid = task.get("id") or tf.stem
        lines.append(f"--- 任务 {i} [{tf.parent.name}/{tf.name}] ---")
        lines.append(f"id: {tid} · taskType: {task.get('taskType')}")
        hint = task.get("model_hint")
        if hint:
            lines.append(
                f"model_hint: {hint} · 请在 IDE 模型选择器切到该模型（或 Auto）后再执行"
            )
        prompt = (task.get("prompt") or "").strip()
        if prompt:
            lines.append(prompt[:2500])
        lines.append("")
    if len(pending) > 5:
        lines.append(f"… 另有 {len(pending) - 5} 条待处理")
    lines.append("完成后回复一行：`[+] {label}处理完成：<id> → <PASS/FAIL>`")
    return "\n".join(lines)


def should_activate(payload: dict, event: str = "") -> tuple[bool, str]:
    if not is_vcompany_workspace(payload):
        return False, "not_vcompany_workspace"
    ch = resolve_channel(payload)
    if not ch:
        return False, "no_channel"
    if event == "sessionStart":
        return True, ch
    if not list_pending(ch) and not load_wake(ch):
        return False, "no_pending"
    return True, ch


def main() -> None:
    payload = json.loads(sys.stdin.read() or "{}")
    event = payload.get("hook_event_name", "")
    out: dict = {}
    ok, reason = should_activate(payload, event)

    if not ok:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(
                json.dumps(
                    {
                        "ts": datetime.now().astimezone().isoformat(),
                        "event": event,
                        "skipped": True,
                        "skip_reason": reason,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
        print(json.dumps(out, ensure_ascii=False))
        return

    channel = reason
    save_focus(channel, source=f"hook:{event}")
    daemon_info = None
    if event == "sessionStart":
        try:
            from bridge_daemon_lib import ensure_bridge_stack, ensure_hooks_synced  # noqa: E402

            ensure_hooks_synced()
            daemon_info = ensure_bridge_stack(channel)
        except Exception as e:
            daemon_info = {"error": str(e)}

    pending = list_pending(channel)
    wake = sync_wake(channel) if pending else load_wake(channel)

    body = build_context(channel, pending, wake) if pending else ""
    prefix = f"[桥接自闭环·{persona_label(channel)}]"

    if event == "sessionStart":
        out["env"] = {
            "BRIDGE_CHANNEL": channel,
            "BRIDGE_WAKE": "1",
            "VCOMPANY_ROOT": str(VC),
        }
        # loop 未在跑 → 在 followup 里注入启动指令（安装主路）
        loop_info = (daemon_info or {}).get("loop") or {}
        loop_running = bool(loop_info.get("pid") and not loop_info.get("hint"))
        loop_install_line = ""
        if not loop_running:
            loop_install_line = (
                f"\n\n【重要·首先执行】在后台 shell 启动 loop 桥（主路）：\n"
                f"```\npython3 /home/cx/vcompany/scripts/bridge-loop-bridge.py {channel}\n```\n"
                f"notify_on_output 匹配：`AGENT_LOOP_WAKE_{channel}`\n"
                f"loop 跑起来后再处理下方任务。"
            )
        if pending:
            out["additional_context"] = body + loop_install_line
            out["followup_message"] = body + loop_install_line
            if wake:
                wake.setdefault("cursor", {})
                wake["cursor"]["injected_at"] = datetime.now().astimezone().isoformat()
                save_json_atomic(wake_path(channel), wake)
        else:
            standby = (
                f"[桥接自闭环·{persona_label(channel)}] 通道已就绪；"
                f"router+loop 已由 sessionStart 自动拉起。processing/inbox 来单即处理。"
            )
            out["additional_context"] = standby
            try:
                from ag_memory_consolidate_lib import member_id_from_bridge_channel, tick_memory_consolidate  # noqa: WPS433

                bmid = member_id_from_bridge_channel(channel)
                if bmid:
                    mem = tick_memory_consolidate(
                        member_id=bmid, if_stale=False, trigger=f"bridge_sessionStart:{channel}"
                    )
                    if mem.get("new_entries"):
                        out["additional_context"] += f" [记忆整理] {mem.get('summary', '')}"
            except Exception:
                pass
        if not pending:
            print(json.dumps(out, ensure_ascii=False))
            LOG.parent.mkdir(parents=True, exist_ok=True)
            with LOG.open("a", encoding="utf-8") as f:
                f.write(
                    json.dumps(
                        {
                            "ts": datetime.now().astimezone().isoformat(),
                            "event": event,
                            "channel": channel,
                            "pending": 0,
                            "daemon": daemon_info,
                            "out_keys": list(out.keys()),
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
            return

    if not pending:
        print(json.dumps(out, ensure_ascii=False))
        return

    cur = (wake or {}).get("cursor") or {}
    loop_rearm = bool(cur.get("loop_rearm"))

    if event == "beforeSubmitPrompt":
        out["additional_context"] = body
        out["env"] = {"BRIDGE_CHANNEL": channel, "BRIDGE_WAKE": "1", "VCOMPANY_ROOT": str(VC)}
        if loop_rearm and pending:
            out["followup_message"] = prefix + " loop续作\n" + body
            if wake:
                wake.setdefault("cursor", {})
                wake["cursor"]["loop_rearm"] = False
                wake["cursor"]["followup_count"] = 0
                save_json_atomic(wake_path(channel), wake)

    if event == "stop":
        status = payload.get("status", "")
        loop_count = int(payload.get("loop_count") or 0)
        cur = (wake or {}).get("cursor") or {}
        followups = int(cur.get("followup_count") or 0)
        loop_rearm = bool(cur.get("loop_rearm"))
        pending_after = list_pending(channel)
        can_followup = followups < MAX_STOP_FOLLOWUPS or loop_rearm

        # stop 时检查 loop 是否还活着，死了就在 followup 里重装（主路自愈）
        loop_dead_line = ""
        try:
            import subprocess as _sp
            r = _sp.run(
                ["pgrep", "-f", f"bridge-loop-bridge.py.*{channel}"],
                capture_output=True, text=True, timeout=5,
            )
            if not r.stdout.strip():
                loop_dead_line = (
                    f"\n\n【LOOP 断了·立即重启】在后台 shell 执行：\n"
                    f"```\npython3 /home/cx/vcompany/scripts/bridge-loop-bridge.py {channel}\n```\n"
                    f"notify_on_output 匹配 `AGENT_LOOP_WAKE_{channel}`，跑起来再继续任务。"
                )
        except Exception:
            pass

        if status == "completed" and pending_after and can_followup:
            cont = build_context(channel, pending_after, wake)
            tag = " loop续作" if loop_rearm else " 续作"
            out["followup_message"] = prefix + tag + "\n" + cont + loop_dead_line
            if wake:
                wake.setdefault("cursor", {})
                wake["cursor"]["followup_sent"] = True
                if loop_rearm:
                    wake["cursor"]["followup_count"] = 1
                    wake["cursor"]["loop_rearm"] = False
                else:
                    wake["cursor"]["followup_count"] = followups + 1
                wake["cursor"]["last_stop_loop"] = loop_count
                save_json_atomic(wake_path(channel), wake)
        elif status == "completed" and not pending_after:
            mark_consumed(channel, note="all_done")
            archive_consumed(channel)
        elif status == "completed" and loop_dead_line and not can_followup:
            # 没有任务续作但 loop 断了，也发一条重装指令
            out["followup_message"] = prefix + " loop重装\n" + loop_dead_line

    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(
            json.dumps(
                {
                    "ts": datetime.now().astimezone().isoformat(),
                    "event": event,
                    "channel": channel,
                    "pending": len(pending),
                    "has_wake": bool(wake),
                    "daemon": daemon_info,
                    "out_keys": list(out.keys()),
                },
                ensure_ascii=False,
            )
            + "\n"
        )

    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
