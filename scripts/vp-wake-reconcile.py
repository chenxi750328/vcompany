#!/usr/bin/env python3
"""小脑 wake 看门狗 — 回收过期/已完成议题的 wake（零 TOKEN，可 cron/systemd）。"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
VC = Path("/home/cx/vcompany")
WAKE = VC / ".vp-brain-wake"


def _load_cerebellum():
    spec = importlib.util.spec_from_file_location("vp_cerebellum", _SCRIPTS / "vp-cerebellum.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def main() -> int:
    cb = _load_cerebellum()
    cfg = cb.load_config()
    cb.purge_invalid_wake()
    cb.reconcile_stale_wake(cfg)
    cb.reclaim_stale_unconsumed_wake(cfg)
    if WAKE.is_file():
        wake = json.loads(WAKE.read_text(encoding="utf-8"))
        did = (wake.get("debate") or {}).get("id", "?")
        consumed = (wake.get("cursor") or {}).get("consumed")
        cb.log_cerebellum(f"watchdog wake remains debate={did} consumed={consumed}")
        print(f"WARN active wake debate={did} consumed={consumed}")
        return 2
    print("OK no active wake")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
