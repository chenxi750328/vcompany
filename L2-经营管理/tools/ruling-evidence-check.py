#!/usr/bin/env python3
"""ruling-evidence-check.py — R-C12-A「已落格/已执行」反纸面落格检测器（开发席陈正飞落格）

VP 2026-10-29 14:31 裁 A（R-C12-A，WO-EXEC-13 §C12）：
  「已落格」裁决 24h 内补可复跑证据（命令 + 输出），否则降回「已裁未执行」；
  禁只用 ruling-execution 一行中文戳交差。
审计真源：AUDIT-SmartAG-V100R001C12-独立审计 C12-3「大量已落格无交付物（WORKER）」。

本工具（只读扫描 + 降级台账追加，不改历史行）：
  1. 扫描执行/裁决台账中「正向执行声明」行（status/action/verdict 含 已落格|已执行|已闭环|done）；
  2. 逐行判证据：evidence 非空，或（命令字段非空 且 输出字段非空）= 可复跑证据；
  3. 无证据行 → 有效状态降为「已裁未执行」；ts 在 24h 窗口内 = 仍可补证据（标注截止）；
  4. 降级记录 append 到 reports/ruling-evidence-downgrades.jsonl（幂等：同 source+ruling_id+ts 不重复）；
  5. 每次运行留痕 reports/ruling-evidence-checks.jsonl（含执行者，无默认身份）。

用法:
   python3 tools/ruling-evidence-check.py --by chenzhengfei
   python3 tools/ruling-evidence-check.py --by chenzhengfei --json
   python3 tools/ruling-evidence-check.py --by chenzhengfei --downgrade   # 追加降级台账
   python3 tools/ruling-evidence-check.py --by chenzhengfei --scan reports/other.jsonl

退出码: 0=无纸面落格行, 1=存在 N 行无证据（已降级口径）, 2=用法/数据错误
"""
from __future__ import annotations

import argparse
import datetime
import fcntl
import json
import os
import sys

BASE = "/home/cx/dptest"

# 默认扫描范围（执行/裁决类台账）
DEFAULT_SCANS = [
    os.path.join(BASE, "reports/ruling-execution.jsonl"),
    os.path.join(BASE, "reports/idle-check-log.jsonl"),
    os.path.join(BASE, "reports/claims.jsonl"),
    os.path.join(BASE, "reports/president-pending-queue.jsonl"),
    os.path.join(BASE, "reports/governance-violations.jsonl"),
]
JSON_BOARD = os.path.join(BASE, "reviews-site/data/pending-rulings.json")

DOWNGRADES = os.path.join(BASE, "reports/ruling-evidence-downgrades.jsonl")
CHECKS = os.path.join(BASE, "reports/ruling-evidence-checks.jsonl")

# 正向执行声明（命中任一字段的值 = 该行声称「已执行/已落格」）
CLAIM_WORDS = ("已落格", "已执行", "已闭环", "已交付", "done", "completed", "PASS")
# 字段级：这些字段的值命中 CLAIM_WORDS 才算声明（note/detail 等叙述字段不算行级状态）
CLAIM_FIELDS = ("status", "action", "verdict", "done", "result", "event")
# 证据字段
CMD_FIELDS = ("evidence_cmd", "command", "cmd", "replay_cmd")
OUT_FIELDS = ("output", "output_excerpt", "exit_code")
FREE_EV = ("evidence", "doc")

# 「可复跑证据」判据（R-C12-A：命令 + 输出级）：
# evidence/doc 等叙述字段只有含具体锚点（路径/命令/行号）才算可复跑；纯中文叙述 = 不算。
CONCRETE_MARKERS = (
    "/home/", "tools/", "scripts/", "reports/", "docs/", "config/", "reviews-site/", "data/",
    "python3", "python ", "bash ", "node ", "grep", "curl", "sha256",
    "exit 0", "exit 1", "exit=0", "rc=0", "rc=1",
    "jsonl", ".json", ".py", ".js", ".md", ".sh", ".html",
)


def is_concrete_anchor(s: str) -> bool:
    if any(m in s for m in CONCRETE_MARKERS):
        return True
    import re
    # 行号锚点：L 前不得紧邻字母/数字/连字符（排除 "R-L1"、"HLD-L3" 这类条目编号）
    return re.search(r"(?<![\w-])L\d{2,6}(-\d{2,6})?|:\d+$|line\s*\d+", s, re.IGNORECASE) is not None


def now_iso():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def parse_ts(s):
    if not s:
        return None
    try:
        dt = datetime.datetime.fromisoformat(str(s).strip())
    except Exception:
        return None
    if dt.tzinfo is None:
        dt = dt.astimezone()  # naive → 本地时区（Asia/Shanghai）
    return dt


def load_rows(path):
    """JSONL / JSON(board) → 行列表。文件缺失 = 跳过（记 skipped）。"""
    if not os.path.isfile(path):
        return None
    try:
        if path.endswith(".jsonl"):
            rows = []
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line:
                        try:
                            rows.append(json.loads(line))
                        except Exception:
                            pass
            return rows
        d = json.load(open(path, encoding="utf-8"))
        if isinstance(d, list):
            return d
        for k in ("items", "rulings", "rows"):
            if isinstance(d.get(k), list):
                return d[k]
        return [d]
    except Exception:
        return None


def row_claim(row):
    """返回命中的 (字段, 值)；无正向声明 → None。"""
    for f in CLAIM_FIELDS:
        v = row.get(f)
        if isinstance(v, str) and any(w in v for w in CLAIM_WORDS):
            # done: true 这类布尔不算（只在字符串字段里判）
            return f, v
    return None


def row_evidence(row):
    """返回 (有证据, 证据描述)。纯中文叙述不算可复跑证据（R-C12-A）。"""
    free = next((str(row[f]).strip() for f in FREE_EV if str(row.get(f) or "").strip()), "")
    if free:
        if is_concrete_anchor(free):
            return True, f"锚点证据={free[:120]}"
        return False, "仅中文叙述（无命令/路径/行号锚点）"
    cmd = next((str(row[f]).strip() for f in CMD_FIELDS if str(row.get(f) or "").strip()), "")
    out = next((row[f] for f in OUT_FIELDS if row.get(f) not in (None, "")), None)
    if cmd and out is not None:
        return True, f"cmd={cmd[:80]} out={str(out)[:60]}"
    if cmd:
        return False, "有命令无输出（不完整）"
    return False, "无任何证据字段"


def row_id(row, path, idx):
    rid = str(row.get("ruling_id") or row.get("id") or row.get("target") or "").strip()
    ts = str(row.get("ts") or row.get("ts_local") or "").strip()
    if rid or ts:
        return f"{rid}|{ts}" if rid and ts else (rid or ts)
    return f"{os.path.basename(path)}:row{idx}"


def append_jsonl(path, entry):
    path = os.path.join(BASE, path) if not os.path.isabs(path) else path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    line = json.dumps(entry, ensure_ascii=False)
    lock = path + ".lock"
    with open(lock, "a", encoding="utf-8") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
                fh.flush()
                os.fsync(fh.fileno())
        finally:
            fcntl.flock(lk, fcntl.LOCK_UN)


def existing_downgrades():
    seen = set()
    if os.path.isfile(DOWNGRADES):
        for line in open(DOWNGRADES, encoding="utf-8"):
            try:
                d = json.loads(line)
                seen.add((d.get("source"), d.get("ruling_ref")))
            except Exception:
                pass
    return seen


def main(argv=None):
    ap = argparse.ArgumentParser(description="R-C12-A「已落格/已执行」反纸面落格检测器")
    ap.add_argument("--by", required=True, help="执行者 AG 席（必填，无默认身份）")
    ap.add_argument("--json", action="store_true", help="JSON 输出")
    ap.add_argument("--window-hours", type=int, default=24, help="补证据窗口小时（默认 24）")
    ap.add_argument("--downgrade", action="store_true", help="把无证据行追加到降级台账（幂等）")
    ap.add_argument("--scan", action="append", default=[], help="追加扫描文件（可重复）")
    ap.add_argument("--no-board", action="store_true", help="不扫描 pending-rulings.json 看板")
    a = ap.parse_args()

    scans = list(dict.fromkeys(a.scan + DEFAULT_SCANS))
    if not a.no_board:
        scans.append(JSON_BOARD)

    total_claims = 0
    ok_rows = []
    bad_rows = []
    skipped = []
    now = datetime.datetime.now().astimezone()

    for path in scans:
        rows = load_rows(path)
        if rows is None:
            skipped.append(path)
            continue
        for idx, row in enumerate(rows):
            if not isinstance(row, dict):
                continue
            claim = row_claim(row)
            if not claim:
                continue
            total_claims += 1
            has_ev, ev_desc = row_evidence(row)
            ref = row_id(row, path, idx)
            ts = parse_ts(row.get("ts"))
            window_left_h = None
            if ts:
                delta = ts - now
                if delta.total_seconds() > 0:
                    window_left_h = round(delta.total_seconds() / 3600, 1)
            if has_ev:
                ok_rows.append({"source": path, "ref": ref, "claim_field": claim[0],
                                "claim": claim[1][:80], "evidence": ev_desc})
            else:
                bad_rows.append({
                    "source": path, "ref": ref, "claim_field": claim[0],
                    "claim": str(claim[1])[:120], "ts": str(row.get("ts") or ""),
                    "evidence_note": ev_desc,
                    "within_24h_window": bool(window_left_h is not None and window_left_h >= 0),
                    "window_hours_left": max(window_left_h, 0) if window_left_h is not None else None,
                    "effective_status": "已裁未执行",
                    "reason": "正向执行声明无命令+输出级可复跑证据（R-C12-A：禁一行中文戳交差）",
                })

    if a.downgrade:
        seen = existing_downgrades()
        appended = 0
        for b in bad_rows:
            key = (b["source"], b["ref"])
            if key in seen:
                continue
            append_jsonl(DOWNGRADES, {"ts": now_iso(), "by_ag": a.by, "source": b["source"],
                                      "ruling_ref": b["ref"], "claimed": b["claim"],
                                      "claimed_ts": b["ts"], "effective_status": b["effective_status"],
                                      "reason": b["reason"],
                                      "rule": "R-C12-A (VP 2026-10-29 裁 A; WO-EXEC-13 §C12)",
                                      "tool": "ruling-evidence-check.py v1"})
            appended += 1

    report = {
        "ts": now_iso(), "by_ag": a.by,
        "rule": "R-C12-A：「已落格」24h 内补可复跑证据（命令+输出），否则降回「已裁未执行」",
        "scanned": [p for p in scans if p not in skipped],
        "skipped_missing": skipped,
        "claims_total": total_claims,
        "with_evidence": len(ok_rows),
        "no_evidence": len(bad_rows),
        "downgrade_appended": (a.downgrade, ) if a.downgrade else None,
        "ok_sample": ok_rows[:10],
        "no_evidence_rows": bad_rows,
    }
    if a.downgrade:
        report["downgrade_appended_count"] = appended

    if a.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    else:
        print(f"R-C12-A 反纸面落格检测 · 执行者 {a.by} · {now_iso()}")
        print(f"扫描 {len(report['scanned'])} 台账（跳过缺失 {len(skipped)}）· 正向执行声明 {total_claims} 行")
        print(f"  ✅ 有可复跑证据 {len(ok_rows)} 行")
        print(f"  ❌ 无证据（有效状态=已裁未执行） {len(bad_rows)} 行")
        for b in bad_rows[:20]:
            win = f"（24h 窗口内剩 {b['window_hours_left']}h，可补）" if b["within_24h_window"] else "（窗口已过）"
            print(f"     - [{b['source'].split('/')[-1]}] {b['ref']}: 「{b['claim'][:50]}」{win} · {b.get('evidence_note','无证据字段')}")
        if len(bad_rows) > 20:
            print(f"     … 其余 {len(bad_rows)-20} 行见 --json")
        if a.downgrade:
            print(f"降级台账追加 {appended} 行 → {DOWNGRADES}")

    append_jsonl(CHECKS, {"ts": now_iso(), "by_ag": a.by, "claims_total": total_claims,
                          "with_evidence": len(ok_rows), "no_evidence": len(bad_rows),
                          "downgrade": a.downgrade, "tool": "ruling-evidence-check.py v1"})
    return 1 if bad_rows else 0


if __name__ == "__main__":
    sys.exit(main())
