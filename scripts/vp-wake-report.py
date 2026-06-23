#!/usr/bin/env python3
"""只读：汇报 .vp-brain-wake 在/不在，及不在时是「已消费」还是「未写入」。

真源（只读，不写盘）：
  - .vp-brain-wake
  - data/.vp-brain-wake.done.jsonl（末行归档）
  - data/.vp-cerebellum-last.json（末 tick 是否 escalate）
  - data/.vp-brain-last-wake.json（末次写 wake）
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

VC = Path(__file__).resolve().parents[1]
WAKE = VC / ".vp-brain-wake"
DONE = VC / "data" / ".vp-brain-wake.done.jsonl"
CEREB_LAST = VC / "data" / ".vp-cerebellum-last.json"
BRAIN_LAST = VC / "data" / ".vp-brain-last-wake.json"


def load_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def parse_ts(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def last_jsonl_row(path: Path) -> dict | None:
    if not path.is_file():
        return None
    for line in reversed(path.read_text(encoding="utf-8").splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            return json.loads(line)
        except json.JSONDecodeError:
            continue
    return None


def report_wake_status() -> dict:
    wake = load_json(WAKE) if WAKE.is_file() else None
    if wake and not (wake.get("cursor") or {}).get("consumed"):
        reason = wake.get("reason") or "?"
        return {
            "wakeFile": "present",
            "absenceReason": None,
            "label": f"待处理（{reason}）",
            "reason": reason,
            "wakeTs": wake.get("ts"),
        }

    last_done = last_jsonl_row(DONE)
    cereb = load_json(CEREB_LAST) or {}
    brain_last = load_json(BRAIN_LAST) or {}

    cur = (last_done or {}).get("cursor") or {}
    done_ts = parse_ts(cur.get("consumed_at") or (last_done or {}).get("ts"))
    cereb_ts = parse_ts(cereb.get("ts"))
    brain_ts = parse_ts(brain_last.get("ts"))
    check_reason = cereb.get("last_check_reason")

    base = {
        "wakeFile": "absent",
        "cerebellumTs": cereb.get("ts"),
        "cerebellumReason": check_reason,
        "lastBrainWakeTs": brain_last.get("ts"),
        "lastBrainWakeReason": brain_last.get("reason"),
    }

    # 小脑 tick 在归档之后，且无 escalate → 未写入
    if cereb_ts and done_ts and cereb_ts > done_ts and not check_reason:
        return {
            **base,
            "absenceReason": "idle",
            "label": "未写入（小脑 tick 无 escalate）",
        }

    if last_done and done_ts:
        archived = (
            cur.get("consumed")
            or cur.get("auto_consumed")
            or cur.get("auto_stale")
            or cur.get("consume_note")
        )
        if archived:
            if cur.get("auto_stale"):
                kind, label = "reclaimed", "超时回收（小脑 reclaim）"
            else:
                kind, label = "consumed", "已消费（归档）"
            return {
                **base,
                "absenceReason": kind,
                "label": label,
                "lastDoneReason": last_done.get("reason"),
                "lastDoneTs": (last_done or {}).get("ts"),
                "lastDoneNote": cur.get("consume_note") or cur.get("note") or "",
            }

    if cereb_ts and not check_reason:
        return {
            **base,
            "absenceReason": "idle",
            "label": "未写入（小脑 tick 无 escalate）",
        }

    if check_reason and not WAKE.is_file():
        return {
            **base,
            "absenceReason": "idle",
            "label": f"未写入（小脑 reason={check_reason}，wake 未落盘或已归档）",
        }

    return {
        **base,
        "absenceReason": "unknown",
        "label": "未知（done.jsonl / cerebellum-last 不足以判定）",
    }


def main() -> int:
    print(json.dumps(report_wake_status(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
