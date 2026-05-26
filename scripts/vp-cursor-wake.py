#!/usr/bin/env python3
"""VP 大脑唤醒：vcompany/.vp-brain-wake → sessionStart 注入 + stop 链式续作。"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
_VC_SCRIPTS = Path("/home/cx/vcompany/scripts")
for _p in (_SCRIPTS, _VC_SCRIPTS):
    if _p.is_dir() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from vp_brain_prompts import debate_brain_instruction, thinking_rules_block  # noqa: E402

VC = Path("/home/cx/vcompany")
WAKE = VC / ".vp-brain-wake"
STEM = VC / "data" / ".vp-stem-state"
LOG = VC / "data/vp-cursor-hook.log"
PLAN = VC / "DAILY-PLAN-TODAY.md"
CONFIG = VC / "data" / "vp-cerebellum-config.json"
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
            "plan_newly_approved",
            "charter_inbox_synced",
            "tier0_p0",
            "debate_tick",
        ],
        "president_rest_hours": [12, 13],
    }


def brain_wake_reasons() -> frozenset:
    return frozenset(
        load_config().get(
            "brain_wake_reasons",
            [
                "gateway_down_escalate",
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


def build_context(wake: dict, stem: dict | None) -> str:
    lines = [
        "【VP·脑干/小脑唤醒】你是陈小五-VP（Cursor 大脑）。",
        f"reason={wake.get('reason', '?')} action={wake.get('action', 'vp_execute')}",
        "",
        thinking_rules_block(),
    ]
    if stem:
        lines.append("")
        lines.append(
            f"stem: plan={stem.get('plan_status')} gateway={stem.get('gateway')} "
            f"charter_inbox={stem.get('charter_inbox')}"
        )
    lines.append(f"日计划: {PLAN}")
    debate = wake.get("debate") or {}
    if debate:
        did = debate.get("id") or "?"
        lines.extend(
            [
                "",
                "---",
                "【左右互搏·小脑→大脑】",
                f"议题 id={did} topic={debate.get('topic')}",
                f"左脑质疑: {debate.get('left_challenge')}",
                debate.get("instruction")
                or debate_brain_instruction(did, str(_SCRIPTS)),
            ]
        )
    lines.append("")
    lines.append("按已批日计划自闭环推进；不催总裁；12:00–14:00 不对总裁发催办。")
    lines.append("处理完本 wake 后：将 .vp-brain-wake 内 cursor.consumed 设为 true。")
    return "\n".join(lines)


def main() -> None:
    payload = json.loads(sys.stdin.read() or "{}")
    event = payload.get("hook_event_name", "")
    out: dict = {}
    block_reason = None

    wake = load_json(WAKE)
    stem = load_json(STEM)

    if wake:
        block_reason = wake_block_reason(wake)

    if event == "sessionStart" and wake and should_wake(wake):
        out["additional_context"] = build_context(wake, stem)
        out["env"] = {"VP_BRAIN_WAKE": "1", "VCOMPANY_ROOT": str(VC)}

    if event == "stop":
        status = payload.get("status", "")
        loop_count = int(payload.get("loop_count") or 0)
        cur = (wake or {}).get("cursor") or {}
        followups = int(cur.get("followup_count") or 0)

        if status == "completed" and wake and should_wake(wake) and followups < MAX_STOP_FOLLOWUPS:
            out["followup_message"] = "[VP自闭环·小脑唤醒]\n" + build_context(wake, stem)
            wake.setdefault("cursor", {})
            wake["cursor"]["followup_sent"] = True
            wake["cursor"]["followup_count"] = followups + 1
            wake["cursor"]["last_stop_loop"] = loop_count
            wake["cursor"]["last_hook_at"] = datetime.now().astimezone().isoformat()
            save_wake(wake)
        elif wake and block_reason in ("followup_already_sent", "consumed") and loop_count >= 1:
            # 打破 stop 空转：已发过 followup 或已消费，不再占 hook
            pass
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
                    "out_keys": list(out.keys()),
                },
                ensure_ascii=False,
            )
            + "\n"
        )

    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
