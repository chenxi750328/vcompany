#!/usr/bin/env python3
"""VP 总裁台自动唤醒 — 小脑 write_wake 后经总裁台同链派发，不依赖 IDE loop。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
WAKE = VC / ".vp-brain-wake"
STATE = VC / "data" / ".vp-console-autowake-state.json"
LOG = VC / "data" / ".vp-console-autowake.jsonl"
CFG_PATH = VC / "data" / "president-channel-config.json"

_SCRIPTS = VC / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))


def _now() -> str:
    return datetime.now().astimezone().isoformat()


def _load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _save_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _append_log(row: dict) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def load_wake() -> dict | None:
    if not WAKE.is_file():
        return None
    try:
        return json.loads(WAKE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def _build_prompt(wake: dict) -> str:
    instruction = (wake.get("instruction") or wake.get("message") or "").strip()
    reason = wake.get("reason") or wake.get("action") or "vp_execute"
    parts = [
        "【VP 自动唤醒·总裁台通道】",
        f"reason={reason}",
        "",
        instruction or "按 wake 真源执行：读 data/vp-go-queue.json、scheduler 快照，推进当前 GO；写 outbox 收据。",
        "",
        "约束：不向总裁索要手工操作；完成后 python3 scripts/vp-wake-consume.py --note console_autowake_done",
    ]
    ae = wake.get("agent_executor")
    if isinstance(ae, dict) and ae.get("woId"):
        parts.extend(
            [
                "",
                f"工单={ae.get('woId')} node={ae.get('currentNodeId')}",
                f"nextAction={ae.get('nextAction') or ''}",
            ]
        )
    return "\n".join(parts).strip()


def _cooldown_ok(cfg: dict, st: dict) -> bool:
    min_sec = int((cfg.get("console_autowake") or {}).get("min_interval_sec") or 120)
    last = st.get("lastDispatchAt")
    if not last:
        return True
    try:
        delta = (datetime.now().astimezone() - datetime.fromisoformat(last)).total_seconds()
    except ValueError:
        return True
    return delta >= min_sec


def _inflight_blocking(st: dict) -> bool:
    inflight = st.get("inflight") or {}
    pid = inflight.get("pid")
    if not pid:
        return False
    if _pid_alive(int(pid)):
        return True
    return False


def tick_console_autowake(cfg: dict | None = None) -> dict:
    """小脑 tick 末尾调用：有未消费 wake 则经总裁台 VP 通道异步派发。"""
    cfg = cfg or _load_json(VC / "data" / "vp-cerebellum-config.json")
    autowake = cfg.get("console_autowake") or {}
    if autowake.get("enabled") is False:
        return {"ok": True, "skipped": True, "reason": "disabled"}

    wake = load_wake()
    if not wake:
        return {"ok": True, "skipped": True, "reason": "no_wake"}

    cur = wake.get("cursor") or {}
    if cur.get("consumed"):
        return {"ok": True, "skipped": True, "reason": "already_consumed"}

    st = _load_json(STATE)
    if _inflight_blocking(st):
        return {"ok": True, "skipped": True, "reason": "inflight", "pid": (st.get("inflight") or {}).get("pid")}
    if not _cooldown_ok(cfg, st):
        return {"ok": True, "skipped": True, "reason": "cooldown"}

    prompt = _build_prompt(wake)
    order_id = f"vp-autowake-{datetime.now().strftime('%Y%m%d-%H%M%S')}"

    from president_console_lib import _dispatch_vp_reliable, post_message  # noqa: E402

    cfg_full = _load_json(CFG_PATH)
    vp_route = (cfg_full.get("routes") or {}).get("human-vp-cursor") or {}

    post_message(
        f"【VP 自动唤醒】{wake.get('reason') or 'vp_execute'} · 经总裁台 Proxy 同步派发",
        role="system",
        kind="vp_console_autowake",
    )
    result = _dispatch_vp_reliable(
        vp_route,
        prompt,
        member_id="human-vp-cursor",
        order_id=order_id,
        backend_id="cursor_proxy",
        as_order=True,
    )

    ts = _now()
    row = {
        "ts": ts,
        "orderId": order_id,
        "wakeReason": wake.get("reason"),
        "route": result.get("route"),
        "ok": bool(result.get("ok")),
        "detail": {k: result.get(k) for k in ("route", "note", "pid", "stdoutPath", "proxy") if result.get(k)},
    }
    _append_log(row)

    if result.get("ok"):
        inflight = {}
        if result.get("pid"):
            inflight = {"pid": result["pid"], "stdoutPath": result.get("stdoutPath"), "startedAt": ts}
        st["lastDispatchAt"] = ts
        st["lastOrderId"] = order_id
        st["lastRoute"] = result.get("route")
        st["inflight"] = inflight
        _save_json(STATE, st)

        if result.get("mode") == "president_cursor_proxy" or result.get("route") in (
            "openclaw_vp_agent_dispatch",
            "cursor_proxy+wake",
            "cursor_proxy",
        ):
            subprocess.run(
                [sys.executable, str(VC / "scripts" / "vp-wake-consume.py"), "--note", "console_autowake_dispatched"],
                cwd=str(VC),
                timeout=15,
                check=False,
            )
            row["consumed"] = True

    return row


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser(description="VP 总裁台自动唤醒（单次 tick）")
    ap.add_argument("--gate", action="store_true", help="仅检查 wake 是否存在且可派发")
    args = ap.parse_args()

    if args.gate:
        wake = load_wake()
        cur = (wake or {}).get("cursor") or {}
        ok = bool(wake) and not cur.get("consumed")
        print(json.dumps({"ok": ok, "hasWake": bool(wake), "consumed": cur.get("consumed")}, ensure_ascii=False))
        return 0 if ok else 1

    out = tick_console_autowake()
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
