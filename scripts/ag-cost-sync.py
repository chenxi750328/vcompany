#!/usr/bin/env python3
"""vcompany AG 开销同步（2026-06-06 重建）。

新增：DeepSeek 余额快照（每次同步存入 data/deepseek-balance-snapshots.json）。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

VC = Path(__file__).resolve().parents[1]
if str(VC / "scripts") not in sys.path:
    sys.path.insert(0, str(VC / "scripts"))

from ag_cost_lib import (  # noqa: E402
    TZ,
    aggregate_lingya_day,
    archive_records,
    build_surfaces_day,
    calc_deepseek_spend_from_snapshots,
    collect_cursor_day,
    collect_gemini_day,
    collect_openclaw_day,
    fetch_lingya_token_log,
    load_archive_for_date,
    load_config,
    now_iso,
    parse_redis_usage,
    resolve_lingya_key,
    snapshot_deepseek_balance,
    tr1_pool_attribution,
    write_daily_closure_snippet,
)

SUMMARY_PATH = VC / "data" / "ag-cost-summary.json"


def load_summary() -> dict:
    if SUMMARY_PATH.exists():
        try:
            return json.loads(SUMMARY_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"version": 1, "days": {}}


def save_summary(summary: dict) -> None:
    SUMMARY_PATH.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"wrote {SUMMARY_PATH}", file=sys.stderr)


def sync_day(cfg: dict, day: str, summary: dict, errors: list) -> dict:
    """Sync one day and return the day dict."""
    # ── Lingya ──────────────────────────────────────────────────────────────
    key = resolve_lingya_key(cfg)
    live_records: list = []
    if key:
        try:
            live_records = fetch_lingya_token_log(cfg, key)
        except Exception as e:
            errors.append(f"lingya fetch: {e}")
    today_records = [
        r for r in live_records
        if datetime.fromtimestamp(r.get("created_at", 0), tz=TZ).strftime("%Y-%m-%d") == day
    ]
    # Merge with archive
    archived = load_archive_for_date(cfg, day)
    archived_ids = {r.get("id") or r.get("created_at") for r in archived}
    merged = archived + [r for r in today_records if (r.get("id") or r.get("created_at")) not in archived_ids]
    if live_records and key:
        try:
            archive_records(cfg, live_records)
        except Exception as e:
            errors.append(f"archive: {e}")
    lingya_day = aggregate_lingya_day(merged, cfg)

    # ── Cursor ──────────────────────────────────────────────────────────────
    try:
        cursor_day = collect_cursor_day(cfg, day)
    except Exception as e:
        errors.append(f"cursor: {e}")
        cursor_day = {"available": False, "costUsd": 0.0}

    # ── Gemini ──────────────────────────────────────────────────────────────
    try:
        gemini_day = collect_gemini_day(cfg, day)
    except Exception as e:
        errors.append(f"gemini: {e}")
        gemini_day = {"available": False}

    # ── OpenClaw / DeepSeek sessions ─────────────────────────────────────────
    try:
        openclaw_day = collect_openclaw_day(cfg, day)
    except Exception as e:
        errors.append(f"openclaw: {e}")
        openclaw_day = {"available": False}

    # ── DeepSeek balance snapshot (NEW) ──────────────────────────────────────
    try:
        ds_bal = snapshot_deepseek_balance(cfg)
    except Exception as e:
        errors.append(f"deepseek balance: {e}")
        ds_bal = {"available": False, "error": str(e)}
    # Calculate daily spend from snapshots
    try:
        ds_spend = calc_deepseek_spend_from_snapshots(cfg, day)
    except Exception as e:
        ds_spend = {"available": False, "error": str(e)}
    deepseek_day = {**ds_bal, "dailySpend": ds_spend}

    # ── Redis ─────────────────────────────────────────────────────────────────
    try:
        redis_u = parse_redis_usage(day)
    except Exception as e:
        errors.append(f"redis: {e}")
        redis_u = {"date": day, "available": False, "byAgentId": {}, "frozen": False}

    # ── Surfaces ─────────────────────────────────────────────────────────────
    try:
        surfaces = build_surfaces_day(cfg, day, lingya_day, cursor_day, gemini_day, openclaw_day, redis_u)
    except Exception as e:
        errors.append(f"surfaces: {e}")
        surfaces = []

    return {
        "lingya": lingya_day,
        "cursor": cursor_day,
        "gemini": gemini_day,
        "openclaw": openclaw_day,
        "deepseek": deepseek_day,
        "redis": redis_u,
        "surfaces": surfaces,
    }


def build_cost_line(summary: dict, today: str, cfg: dict, lingya_total: float | None = None) -> str:
    day = summary.get("days", {}).get(today, {})
    lingya = day.get("lingya", {})
    cursor = day.get("cursor", {})
    oc = day.get("openclaw", {})
    ds = day.get("deepseek", {}).get("dailySpend", {})
    main_msgs = sum(
        v.get("messages", 0) for v in oc.get("byAgentId", {}).values()
        if isinstance(v, dict)
    )
    missing = []
    if not cursor.get("available"):
        missing.append("CursorIDE")
    if not day.get("gemini", {}).get("available"):
        missing.append("GeminiVS")

    parts = [
        f"灵芽¥{lingya.get('cny', 0):.2f}",
        f"Cursor${cursor.get('costUsd', 0):.2f}",
    ]
    ds_spend = ds.get("spendCny")
    if ds_spend is not None:
        parts.append(f"DS¥{ds_spend:.2f}")
    parts.append(f"main心跳{main_msgs}msg")
    if missing:
        parts.append(f"缺:{'+'.join(missing)}")
    # 累计灵芽 = 配置文件记录的已知实际总额
    total_cny = summary.get("lingyaTotalCny")
    if total_cny is None:
        lingya_cfg = cfg.get("lingya", {})
        total_cny = lingya_cfg.get("totalAccumulatedCny", 0)
    if total_cny and total_cny > 0:
        parts.append(f"灵芽累计¥{total_cny:.0f}")
    return " · ".join(parts)


def main() -> int:
    p = argparse.ArgumentParser(description="Sync company AG cost from Lingya + Redis + DeepSeek")
    p.add_argument("--days", type=int, default=1, help="days of history")
    p.add_argument("--write-closure", action="store_true")
    p.add_argument("--json", action="store_true")
    args = p.parse_args()

    cfg = load_config()
    today = datetime.now(TZ).strftime("%Y-%m-%d")
    summary = load_summary()
    errors: list = []

    days_to_sync = [
        (datetime.now(TZ) - timedelta(days=i)).strftime("%Y-%m-%d")
        for i in range(args.days)
    ]

    for day in days_to_sync:
        day_data = sync_day(cfg, day, summary, errors)
        if "days" not in summary:
            summary["days"] = {}
        summary["days"][day] = day_data
        if args.write_closure:
            try:
                write_daily_closure_snippet(day, summary, cfg)
            except Exception as e:
                errors.append(f"closure: {e}")

    summary["version"] = 1
    summary["syncedAt"] = now_iso()
    summary["today"] = today
    summary.pop("lingyaAccount", None)
    summary.pop("lingyaAccountTotalCny", None)
    summary["errors"] = errors

    cost_line = build_cost_line(summary, today, cfg)
    summary["costLine"] = cost_line
    print(cost_line)

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))

    save_summary(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
