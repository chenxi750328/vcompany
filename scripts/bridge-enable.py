#!/usr/bin/env python3
"""桥接小脑一键使能 — 用户说「启动你的小脑」时由 AG 执行。

用法:
  python3 scripts/bridge-enable.py chenfangsi
  python3 scripts/bridge-enable.py chenfangzhu
  python3 scripts/bridge-enable.py both
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

VC = Path("/home/cx/vcompany")
_SCRIPTS = VC / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from bridge_daemon_lib import ensure_bridge_stack  # noqa: E402
from bridge_loop_lib import list_pending, tick_channel  # noqa: E402
from bridge_wake_store import BRIDGE_CHANNELS, write_wake  # noqa: E402

ALIASES = {
    "思": "chenfangsi",
    "柱": "chenfangzhu",
    "陈方思": "chenfangsi",
    "陈方柱": "chenfangzhu",
    "si": "chenfangsi",
    "zhu": "chenfangzhu",
    "both": "both",
    "all": "both",
}


def resolve_arg(raw: str) -> str | list[str]:
    ch = ALIASES.get(raw.strip(), raw.strip())
    if ch == "both":
        return list(BRIDGE_CHANNELS)
    if ch in BRIDGE_CHANNELS:
        return [ch]
    print(f"未知通道: {raw}（支持: {', '.join(BRIDGE_CHANNELS)} / both）", file=sys.stderr)
    sys.exit(1)


def _latest_outbox(channel: str) -> dict | None:
    root = VC / "data" / channel / "outbox"
    if not root.is_dir():
        return None
    files = sorted(root.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        return None
    try:
        ob = json.loads(files[0].read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    return {
        "id": ob.get("id"),
        "route": ob.get("route"),
        "status": ob.get("status"),
        "finishedAt": ob.get("finishedAt"),
        "path": str(files[0]),
    }


def enable_channel(channel: str) -> dict:
    stack = ensure_bridge_stack(channel)
    pending = list_pending(channel)
    wake_task = None
    if pending:
        tf, task = pending[0]
        write_wake(channel, task, str(tf), reason="bridge_enable")
        wake_task = {"id": task.get("id") or tf.stem, "file": str(tf), "taskType": task.get("taskType")}
    loop = tick_channel(channel, emit_stdout=False)
    hint = "立即处理 data/{ch}/processing/ 写 outbox 归档 done".format(ch=channel)
    if not pending:
        lo = _latest_outbox(channel)
        if lo and str(lo.get("route") or "").startswith("headless:"):
            hint = (
                f"processing 为空：最近任务 {lo.get('id')} 已被路由器 headless({lo.get('route')}) 消费。"
                f"deep_review 才会进 processing 等你 IDE 处理。"
            )
        elif lo:
            hint = f"processing 为空；最近 outbox={lo.get('id')} route={lo.get('route')}。无新单则待命。"
        else:
            hint = "processing/inbox 均无积压，待命。"
    return {
        "channel": channel,
        "persona": {"chenfangsi": "陈方思", "chenfangzhu": "陈方柱"}.get(channel, channel),
        "stack": stack,
        "pending": len(pending),
        "headTask": wake_task,
        "latestOutbox": _latest_outbox(channel),
        "loop": loop,
        "next": hint,
    }


def main() -> None:
    raw = sys.argv[1] if len(sys.argv) > 1 else "chenfangsi"
    channels = resolve_arg(raw)
    results = [enable_channel(ch) for ch in channels]
    out = {"ok": True, "enabled": results}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    for r in results:
        p = r["pending"]
        tag = "已就绪" if p == 0 else f"待处理 {p} 条"
        print(f"[+] {r['persona']}小脑 {tag} · router/loop/hook 已使能", flush=True)


if __name__ == "__main__":
    main()
