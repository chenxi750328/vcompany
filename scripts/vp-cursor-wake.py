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

from vp_brain_prompts import format_wake_message  # noqa: E402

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


def main() -> None:
    payload = json.loads(sys.stdin.read() or "{}")
    event = payload.get("hook_event_name", "")
    out: dict = {}
    block_reason = None

    wake = load_json(WAKE)
    stem = load_json(STEM)

    if wake and (wake.get("cursor") or {}).get("consumed"):
        archive_consumed_wake(wake)
        wake = None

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
        elif wake and should_wake(wake) is False and (wake.get("cursor") or {}).get("followup_sent"):
            archive_consumed_wake({**wake, "cursor": {**(wake.get("cursor") or {}), "consumed": True}})
            wake = None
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
