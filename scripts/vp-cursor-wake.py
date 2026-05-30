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

from vp_brain_prompts import format_wake_message  # noqa: E402

VC = Path("/home/cx/vcompany")
WAKE = VC / ".vp-brain-wake"
STEM = VC / "data" / ".vp-stem-state"
LOG = VC / "data/vp-cursor-hook.log"
PLAN = VC / "DAILY-PLAN-TODAY.md"
CONFIG = VC / "data" / "vp-cerebellum-config.json"
SCOPE = VC / "data" / ".vp-cursor-hook-scope.json"
MAX_STOP_FOLLOWUPS = 1
DEFAULT_WORKSPACE_ROOTS = ("/home/cx/agentfuture", "/home/cx/vcompany")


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
    data = load_json(SCOPE)
    if not data:
        return {
            "requireWorkspaceMatch": True,
            "workspaceRoots": list(DEFAULT_WORKSPACE_ROOTS),
        }
    return data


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


def workspace_allowed(payload: dict) -> tuple[bool, str]:
    """避免全局 hook 把 VP 小脑唤醒注入到无关 Cursor 会话。"""
    scope = load_hook_scope()
    if not scope.get("requireWorkspaceMatch", True):
        return True, "scope_disabled"
    allowed: list[str] = []
    for p in scope.get("workspaceRoots") or DEFAULT_WORKSPACE_ROOTS:
        try:
            allowed.append(str(Path(p).resolve()))
        except OSError:
            allowed.append(p)
    roots = extract_workspace_roots(payload)
    if not roots:
        return False, "no_workspace_in_payload"
    for r in roots:
        for a in allowed:
            if r == a or r.startswith(a + os.sep):
                return True, f"matched:{a}"
    return False, f"mismatch:{roots[:3]}"


def main() -> None:
    payload = json.loads(sys.stdin.read() or "{}")
    event = payload.get("hook_event_name", "")
    out: dict = {}
    block_reason = None
    ws_ok, ws_reason = workspace_allowed(payload)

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
                        "workspace_roots": extract_workspace_roots(payload),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
        print(json.dumps(out, ensure_ascii=False))
        return

    wake = load_json(WAKE)
    stem = load_json(STEM)

    if wake and (wake.get("cursor") or {}).get("consumed"):
        archive_consumed_wake(wake)
        wake = None

    wake = maybe_expire_stale_wake(wake)
    stem = load_json(STEM)

    if wake:
        block_reason = wake_block_reason(wake)

    if event == "sessionStart" and wake and should_wake(wake):
        out["additional_context"] = build_context(wake, stem)
        out["env"] = {"VP_BRAIN_WAKE": "1", "VCOMPANY_ROOT": str(VC)}
        wake.setdefault("cursor", {})
        wake["cursor"]["injected_at"] = datetime.now().astimezone().isoformat()
        save_wake(wake)

    if event == "beforeSubmitPrompt" and wake and should_wake(wake):
        ctx = build_context(wake, stem)
        prefix = "[VP自闭环·总裁令]\n" if wake.get("reason") == "president_order" else "[VP自闭环·待处理唤醒]\n"
        body = prefix + ctx
        out["additional_context"] = body
        out["env"] = {"VP_BRAIN_WAKE": "1", "VCOMPANY_ROOT": str(VC)}
        wake.setdefault("cursor", {})
        wake["cursor"]["injected_at"] = datetime.now().astimezone().isoformat()
        save_wake(wake)
        # 仅总裁令用 followup 拉起；互搏 debate_tick 禁止 stop/followup 连环
        if wake.get("reason") == "president_order":
            out["followup_message"] = body

    if event == "stop":
        status = payload.get("status", "")
        loop_count = int(payload.get("loop_count") or 0)
        cur = (wake or {}).get("cursor") or {}
        followups = int(cur.get("followup_count") or 0)
        reason = (wake or {}).get("reason")

        if reason == "debate_tick":
            max_fu = 0
        elif reason == "president_order":
            max_fu = 2
        else:
            max_fu = MAX_STOP_FOLLOWUPS
        if status == "completed" and wake and should_wake(wake) and followups < max_fu:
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
                    "out_keys": list(out.keys()),
                },
                ensure_ascii=False,
            )
            + "\n"
        )

    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
