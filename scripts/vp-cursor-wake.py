#!/usr/bin/env python3
"""VP 大脑唤醒：vcompany/.vp-brain-wake → sessionStart 注入 + stop 链式续作。"""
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

from vp_brain_prompts import format_wake_followup, format_wake_message  # noqa: E402

VC = Path("/home/cx/vcompany")
WAKE = VC / ".vp-brain-wake"
STEM = VC / "data" / ".vp-stem-state"
LOG = VC / "data/vp-cursor-hook.log"
PLAN = VC / "DAILY-PLAN-TODAY.md"
CONFIG = VC / "data" / "vp-cerebellum-config.json"
SCOPE = VC / "data" / ".vp-cursor-hook-scope.json"
VP_FOCUS = VC / "data" / ".vp-ide-focus.json"
VP_MEMBER = "human-vp"
MAX_STOP_FOLLOWUPS = 1


def load_config() -> dict:
    if CONFIG.is_file():
        try:
            return json.loads(CONFIG.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {
        "brain_wake_reasons": [
            "gateway_down_escalate",
            "president_order",
            "plan_newly_approved",
            "charter_inbox_synced",
            "tier0_p0",
            "debate_tick",
        ],
        "president_rest_hours": [12, 13],
        "debate": {
            "stale_unconsumed_min": 20,
            "stale_after_followup_min": 10,
        },
    }


def wake_age_minutes(wake: dict) -> float | None:
    ts = wake.get("ts")
    if not ts:
        return None
    try:
        return (datetime.now().astimezone() - datetime.fromisoformat(ts)).total_seconds() / 60
    except ValueError:
        return None


def maybe_expire_stale_wake(wake: dict | None) -> dict | None:
    """Hook 侧：过久未 consumed 的 wake 归档，避免会话 ERROR/空转。"""
    if not wake:
        return None
    cur = wake.get("cursor") or {}
    if cur.get("consumed"):
        return wake
    if wake.get("reason") == "president_order":
        return wake
    cfg = load_config()
    debate_cfg = cfg.get("debate") or {}
    stale_min = int(debate_cfg.get("stale_unconsumed_min", 30))
    followup_stale = int(debate_cfg.get("stale_after_followup_min", 15))
    age = wake_age_minutes(wake)
    if age is None:
        return wake
    if wake.get("reason") == "agent_executor_wake":
        stale_min = max(stale_min, 60)
        followup_stale = max(followup_stale, 45)
    expired = False
    if cur.get("followup_sent") and age >= followup_stale:
        expired = True
        note = f"hook expire after followup {age:.0f}min"
    elif age >= stale_min:
        expired = True
        note = f"hook expire stale {age:.0f}min"
    if not expired:
        return wake
    wake.setdefault("cursor", {})
    wake["cursor"]["consumed"] = True
    wake["cursor"]["auto_consumed"] = True
    wake["cursor"]["auto_consumed_reason"] = note
    archive_consumed_wake(wake)
    return None


def brain_wake_reasons() -> frozenset:
    return frozenset(
        load_config().get(
            "brain_wake_reasons",
            [
                "gateway_down_escalate",
                "president_order",
                "plan_newly_approved",
                "charter_inbox_synced",
                "tier0_p0",
                "debate_tick",
            ],
        )
    )


def president_rest() -> bool:
    return datetime.now().hour in load_config().get("president_rest_hours", [12, 13])


def load_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"raw": path.read_text(encoding="utf-8")}


def save_wake(wake: dict) -> None:
    WAKE.write_text(json.dumps(wake, ensure_ascii=False, indent=2), encoding="utf-8")


def wake_block_reason(wake: dict) -> str | None:
    """返回阻止唤醒的原因（调试用）。"""
    if not wake:
        return "no_wake"
    if president_rest() and wake.get("reason") != "gateway_down_escalate":
        if wake.get("reason") == "agent_executor_wake":
            try:
                from cursor_agent_run_lib import active_wo_id, load_registry  # noqa: WPS433

                wid = active_wo_id()
                if (
                    (load_registry().get("workOrders") or {}).get(wid or "") or {}
                ).get("mode") == "test":
                    pass
                else:
                    return "president_rest"
            except Exception:
                return "president_rest"
        else:
            return "president_rest"
    if not wake.get("escalate"):
        return "missing_escalate"
    if wake.get("reason") not in brain_wake_reasons() and not wake.get("escalate"):
        return "reason_not_allowed"
    cur = wake.get("cursor") or {}
    if cur.get("consumed"):
        return "consumed"
    if cur.get("followup_sent"):
        return "followup_already_sent"
    return None


def should_wake(wake: dict) -> bool:
    return wake_block_reason(wake) is None


def archive_consumed_wake(wake: dict) -> None:
    """已消费 wake 挪走，避免 stop hook 反复 has_wake 拖慢/重连。"""
    if not (wake.get("cursor") or {}).get("consumed"):
        return
    done = VC / "data" / ".vp-brain-wake.done.jsonl"
    done.parent.mkdir(parents=True, exist_ok=True)
    with done.open("a", encoding="utf-8") as f:
        f.write(json.dumps(wake, ensure_ascii=False) + "\n")
    WAKE.unlink(missing_ok=True)


def build_context(wake: dict, stem: dict | None) -> str:
    """每次从 JSON 重组全文（议题+任务+思维规则），避免旧 wake_message 覆盖原内容。"""
    return format_wake_message(wake, stem, plan_path=PLAN, scripts_dir=_VC_SCRIPTS)


def load_hook_scope() -> dict:
    return load_json(SCOPE) or {}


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


def member_from_workspace_roots(roots: list[str]) -> str | None:
    """多根 workspace 含 data/human-vp 时自动识别 VP（同 bridge chenfangsi）。"""
    for r in roots:
        marker = f"/data/{VP_MEMBER}"
        if r.endswith(marker) or r.rstrip("/").endswith(f"/{VP_MEMBER}"):
            return VP_MEMBER
    return None


def is_vcompany_workspace(payload: dict) -> bool:
    vc = str(VC.resolve())
    for r in extract_workspace_roots(payload):
        if r == vc or r.startswith(vc + os.sep):
            return True
    return False


def load_vp_focus() -> dict | None:
    return load_json(VP_FOCUS)


def save_vp_focus(*, source: str, workspace_roots: list[str] | None = None) -> None:
    """同 bridge-ide-focus：绑定 IDE 窗口到 human-vp。"""
    prev = load_vp_focus() or {}
    roots = workspace_roots if workspace_roots is not None else prev.get("workspace_roots") or []
    VP_FOCUS.parent.mkdir(parents=True, exist_ok=True)
    VP_FOCUS.write_text(
        json.dumps(
            {
                "memberId": VP_MEMBER,
                "workspace_roots": roots,
                "ts": datetime.now().astimezone().isoformat(),
                "source": source,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def _roots_match(focus_roots: list, payload_roots: list[str]) -> bool:
    if not focus_roots:
        return True
    if not payload_roots:
        return False
    for fr in focus_roots:
        frp = str(Path(fr).resolve())
        for pr in payload_roots:
            prp = str(Path(pr).resolve())
            if prp == frp or prp.startswith(frp + os.sep) or frp.startswith(prp + os.sep):
                return True
    return False


def vp_session_claimed(payload: dict) -> bool:
    """Cursor 在 sessionStart 为本 Agent 会话注入的 env；与其它窗口隔离。"""
    env = payload.get("env") or {}
    ch = env.get("VP_BRAIN_CHANNEL") or os.environ.get("VP_BRAIN_CHANNEL")
    return ch in (VP_MEMBER, "human-vp-cursor")


def workspace_allows_vp_session(payload: dict) -> bool:
    roots = extract_workspace_roots(payload)
    if member_from_workspace_roots(roots):
        return True
    home = str(Path("/home/cx").resolve())
    vc = str(VC.resolve())
    for r in roots:
        if r == home or r.startswith(home + os.sep) or r == vc or r.startswith(vc + os.sep):
            return True
    return False


def resolve_vp_member(payload: dict) -> str | None:
    from_ws = member_from_workspace_roots(extract_workspace_roots(payload))
    if from_ws:
        return from_ws
    if workspace_allows_vp_session(payload):
        return VP_MEMBER
    return None


def should_activate_vp(payload: dict, event: str = "") -> tuple[bool, str]:
    from_ws = member_from_workspace_roots(extract_workspace_roots(payload))
    if from_ws:
        return True, from_ws
    if not workspace_allows_vp_session(payload):
        return False, "workspace_not_allowed"
    if event == "sessionStart":
        return True, VP_MEMBER
    if event in ("stop", "beforeSubmitPrompt"):
        if vp_session_claimed(payload):
            return True, VP_MEMBER
        return False, "vp_session_not_claimed"
    return True, VP_MEMBER


def workspace_allowed(payload: dict, event: str = "") -> tuple[bool, str]:
    ok, reason = should_activate_vp(payload, event)
    if ok:
        return True, f"vp:{reason}"
    return False, reason


def main() -> None:
    payload = json.loads(sys.stdin.read() or "{}")
    event = payload.get("hook_event_name", "")
    out: dict = {}
    block_reason = None
    ws_ok, ws_reason = workspace_allowed(payload, event)

    if not ws_ok:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(
                json.dumps(
                    {
                        "ts": datetime.now().astimezone().isoformat(),
                        "event": event,
                        "skipped": True,
                        "skip_reason": ws_reason,
                        "workspace_roots": extract_workspace_roots(payload)[:3],
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
        print(json.dumps(out, ensure_ascii=False))
        return

    # sessionStart / 发话前：机器自启小脑+router+hooks（无需人手开终端）
    if event in ("sessionStart", "beforeSubmitPrompt"):
        try:
            from bridge_daemon_lib import ensure_boot_stack  # noqa: WPS433

            ensure_boot_stack()
        except Exception:
            pass

    wake = load_json(WAKE)
    stem = load_json(STEM)

    if wake and (wake.get("cursor") or {}).get("consumed"):
        archive_consumed_wake(wake)
        wake = None

    wake = maybe_expire_stale_wake(wake)
    stem = load_json(STEM)

    # sessionStart：本会话自声明 VP 通道（env 仅本会话）；禁止注 wake 全文
    if event == "sessionStart" and ws_ok:
        out.setdefault("env", {})
        out["env"].update(
            {
                "VP_BRAIN_CHANNEL": VP_MEMBER,
                "VCOMPANY_ROOT": str(VC),
            }
        )
        ctx_parts = [
            "[VP小脑·human-vp] 本会话已声明 VP 通道；",
            "各窗口可各自恢复小脑；wake 仅经本会话 stop-hook/LOOP 注入，不串其它聊天。",
        ]
        try:
            from ag_memory_consolidate_lib import tick_memory_consolidate  # noqa: WPS433

            mc_cfg = load_config().get("memory_consolidate") or {}
            if mc_cfg.get("enabled", True):
                always = mc_cfg.get("session_start_always", True)
                mem = tick_memory_consolidate(
                    member_id=VP_MEMBER,
                    if_stale=not always,
                    trigger="sessionStart",
                )
                if mem.get("ran") and mem.get("new_entries"):
                    ctx_parts.append(f"[VP·记忆整理] {mem.get('summary', '')}")
                elif mem.get("skipped") == "fresh":
                    ctx_parts.append("[VP·记忆整理] 距上次整理尚新，已跳过")
        except Exception:
            pass
        # LOOP 自愈：断链或积压 wake 时 sessionStart 自动 followup（§4.8.9 · 仿桥接 sessionStart）
        try:
            from ag_loop_health_lib import (  # noqa: WPS433
                build_loop_rearm_followup,
                loop_rearm_needed,
                wake_unconsumed,
            )

            if loop_rearm_needed("vp"):
                rearm = build_loop_rearm_followup("vp", has_wake=wake_unconsumed("vp"))
                ctx_parts.append(rearm)
                out["followup_message"] = rearm
        except Exception:
            pass
        out["additional_context"] = "".join(ctx_parts)

    if wake:
        block_reason = wake_block_reason(wake)

    # beforeSubmitPrompt：仅记忆 enrich（跟活动会话走，禁止注 wake）
    if event == "beforeSubmitPrompt" and vp_session_claimed(payload):
        mrc = load_config().get("memory_recall") or {}
        if mrc.get("on_chat_submit", True):
            try:
                from vp_memory_recall_lib import (  # noqa: WPS433
                    extract_chat_prompt,
                    format_chat_recall_context,
                    recall_for_query,
                )

                chat_q = extract_chat_prompt(payload)
                min_len = int(mrc.get("chat_min_chars", 4))
                if len(chat_q) >= min_len:
                    recall = recall_for_query(chat_q, load_config(), stem)
                    ctx = format_chat_recall_context(recall or {})
                    if ctx:
                        out["additional_context"] = ctx
            except Exception:
                pass

    if event == "beforeSubmitPrompt" and wake and should_wake(wake):
        block_reason = block_reason or "beforeSubmitPrompt_no_wake_inject"

    if event == "stop":
        status = payload.get("status", "")
        loop_count = int(payload.get("loop_count") or 0)
        cur = (wake or {}).get("cursor") or {}
        followups = int(cur.get("followup_count") or 0)
        reason = (wake or {}).get("reason")

        if reason == "debate_tick":
            max_fu = 0
        elif reason in ("president_order", "agent_executor_wake", "m0_roster_stall"):
            max_fu = 2
        else:
            max_fu = MAX_STOP_FOLLOWUPS
        if (
            event == "stop"
            and status == "completed"
            and wake
            and should_wake(wake)
            and followups < max_fu
        ):
            if reason == "agent_executor_wake":
                fu = format_wake_followup(wake)
                inst = wake.get("instruction") or ""
                out["followup_message"] = fu + (f"\n\n{inst}" if inst else "")
            else:
                out["followup_message"] = "[VP自闭环·小脑唤醒]\n" + build_context(wake, stem)
            wake.setdefault("cursor", {})
            wake["cursor"]["followup_sent"] = True
            wake["cursor"]["followup_count"] = followups + 1
            wake["cursor"]["last_stop_loop"] = loop_count
            wake["cursor"]["last_hook_at"] = datetime.now().astimezone().isoformat()
            save_wake(wake)
        elif wake and block_reason == "followup_already_sent":
            wake.setdefault("cursor", {})
            if not wake["cursor"].get("consumed"):
                wake["cursor"]["consumed"] = True
                wake["cursor"]["auto_consumed"] = True
                wake["cursor"]["auto_consumed_reason"] = "followup_already_sent"
            archive_consumed_wake(wake)
            wake = None
        elif wake and block_reason and loop_count >= 2:
            wake.setdefault("cursor", {})
            if not wake["cursor"].get("consumed"):
                wake["cursor"]["consumed"] = True
                wake["cursor"]["auto_consumed"] = True
                wake["cursor"]["auto_consumed_reason"] = block_reason
                save_wake(wake)

    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(
            json.dumps(
                {
                    "ts": datetime.now().astimezone().isoformat(),
                    "event": event,
                    "has_wake": bool(wake),
                    "rest": president_rest(),
                    "block_reason": block_reason,
                    "workspace": ws_reason,
                    "vp_member": resolve_vp_member(payload),
                    "out_keys": list(out.keys()),
                },
                ensure_ascii=False,
            )
            + "\n"
        )

    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
