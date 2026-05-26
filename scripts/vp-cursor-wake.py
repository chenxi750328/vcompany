#!/usr/bin/env python3
"""VP 大脑唤醒：vcompany/.vp-brain-wake → sessionStart 注入 + stop 链式续作。"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
WAKE = VC / ".vp-brain-wake"
STEM = VC / "data/.vp-stem-state"
LOG = VC / "data/vp-cursor-hook.log"
PLAN = VC / "DAILY-PLAN-TODAY.md"
CONFIG = VC / "data" / "vp-cerebellum-config.json"


def load_config() -> dict:
    if CONFIG.is_file():
        try:
            return json.loads(CONFIG.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {"brain_wake_reasons": ["gateway_down_escalate", "plan_newly_approved", "charter_inbox_synced", "tier0_p0"], "president_rest_hours": [12, 13]}


def brain_wake_reasons() -> frozenset:
    return frozenset(
        load_config().get(
            "brain_wake_reasons",
            ["gateway_down_escalate", "plan_newly_approved", "charter_inbox_synced", "tier0_p0", "debate_tick"],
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


def build_context(wake: dict, stem: dict | None) -> str:
    lines = [
        "【VP·脑干/小脑唤醒】你是陈小五-VP（Cursor 大脑）。",
        f"reason={wake.get('reason', '?')} action={wake.get('action', 'vp_execute')}",
    ]
    if stem:
        lines.append(
            f"stem: plan={stem.get('plan_status')} gateway={stem.get('gateway')} "
            f"charter_inbox={stem.get('charter_inbox')}"
        )
    lines.append(f"日计划: {PLAN}")
    debate = wake.get("debate") or {}
    if debate:
        lines.append("---")
        lines.append("【左右互搏·小脑→大脑】")
        lines.append(f"议题 id={debate.get('id')} topic={debate.get('topic')}")
        lines.append(f"左脑质疑: {debate.get('left_challenge')}")
        lines.append(debate.get("instruction", "先支持后反对，再给 TR1 结论或 defer。"))
    lines.append("按已批日计划自闭环推进；不催总裁；12:00–14:00 不对总裁发催办。")
    return "\n".join(lines)


def should_wake(wake: dict) -> bool:
    """仅升级类理由才触发 sessionStart / stop（省 TOKEN）。"""
    if president_rest() and wake.get("reason") != "gateway_down_escalate":
        return False
    if wake.get("reason") not in brain_wake_reasons() and not wake.get("escalate"):
        return False
    cur = wake.get("cursor") or {}
    return not cur.get("consumed", False)


def main() -> None:
    payload = json.loads(sys.stdin.read() or "{}")
    event = payload.get("hook_event_name", "")
    out: dict = {}

    wake = load_json(WAKE)
    stem = load_json(STEM)

    if event == "sessionStart" and wake and should_wake(wake):
        out["additional_context"] = build_context(wake, stem)
        out["env"] = {"VP_BRAIN_WAKE": "1", "VCOMPANY_ROOT": str(VC)}

    if event == "stop":
        status = payload.get("status", "")
        loop_count = int(payload.get("loop_count") or 0)
        if status == "completed" and wake and should_wake(wake) and loop_count < 2:
            out["followup_message"] = (
                "[VP自闭环·小脑唤醒]\n" + build_context(wake, stem)
            )
            wake.setdefault("cursor", {})
            wake["cursor"]["last_stop_loop"] = loop_count + 1
            wake["cursor"]["last_hook_at"] = datetime.now().astimezone().isoformat()
            WAKE.write_text(json.dumps(wake, ensure_ascii=False, indent=2), encoding="utf-8")

    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(
            json.dumps(
                {
                    "ts": datetime.now().astimezone().isoformat(),
                    "event": event,
                    "has_wake": bool(wake),
                    "rest": president_rest(),
                    "out_keys": list(out.keys()),
                },
                ensure_ascii=False,
            )
            + "\n"
        )

    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
