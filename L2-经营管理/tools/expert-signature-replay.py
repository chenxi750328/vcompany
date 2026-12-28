#!/usr/bin/env python3
"""缺口②：专家交付件署名账本回放。

账本只追加。同一文件出现多行时，只核对最新一行（文件还在、sha256 前缀对得上）。
旧行算被更新覆盖，不算失败。不写签字、不做独立复核结论。

用法:
  python3 tools/expert-signature-replay.py
  python3 tools/expert-signature-replay.py --seat chenxiaojiu
  python3 tools/expert-signature-replay.py --session $DSH_SESSION_ID
exit 0 = 现行行全部对得上；exit 1 = 有缺失、哈希对不上，或过滤后没有现行行。
"""

import hashlib
import json
import os
import sys
from collections import Counter
import subprocess
import datetime

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(BASE, "reports", "expert-signature-ledger.jsonl")


def _diag(art):
    """FAIL 时给出可判读的现场：mtime / git 是否 M / 最近一次提交。（2026-11-20 加，VP 建议）"""
    fp = os.path.join(BASE, art)
    parts = []
    try:
        st = os.stat(fp)
        parts.append("mtime=" + datetime.datetime.fromtimestamp(st.st_mtime).strftime("%m-%d %H:%M"))
    except OSError:
        return "  diag: 文件不存在"
    try:
        g = subprocess.run(["git", "status", "--porcelain", "--", art], cwd=BASE,
                           capture_output=True, text=True, timeout=8)
        parts.append("git=" + (g.stdout.strip() or "clean"))
    except Exception:
        parts.append("git=(err)")
    try:
        g2 = subprocess.run(["git", "log", "-1", "--format=%h %an %ad", "--date=format:%m-%d %H:%M", "--", art],
                            cwd=BASE, capture_output=True, text=True, timeout=8)
        parts.append("last_commit=" + (g2.stdout.strip() or "(none)"))
    except Exception:
        pass
    return "  diag: " + " ｜ ".join(parts)


def _ts(r):
    return str(r.get("timestamp") or "")


def latest_per_artifact(arts):
    """每个 artifact 取 timestamp 最大的一行（同 ts 取文件序后者）。

    不能用「文件序最后一条」：台账追加顺序 ≠ 时间序，且历史行可能有补录。
    2026-11-20 修（VP 报假 FAIL：拿 10-21 的旧捕获当"最新"，去比 10-24 已更新的文件）。
    """
    latest = {}
    superseded = 0
    for r in arts:
        art = r.get("artifact")
        if not art:
            continue
        cur = latest.get(art)
        if cur is None:
            latest[art] = r
            continue
        superseded += 1
        if _ts(r) >= _ts(cur):
            latest[art] = r
    return list(latest.values()), superseded


def main():
    p = _UP()
    p.add_argument("--seat", default="", help="authored_by_seat 子串过滤（本席自回放）")
    p.add_argument("--session", default="", help="session_id 精确过滤")
    a = p.parse_args()

    if not os.path.isfile(LEDGER):
        print("FAIL missing ledger", LEDGER)
        return 1
    rows = []
    for line in open(LEDGER, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        rows.append(json.loads(line))
    arts = [r for r in rows if r.get("artifact")]
    # 治理豁免（2026-10-29 VP 裁）：data/*/memory/recent.md 是 COG 纪律「每轮必写」的易变私有工作态，
    # 非稳定交付物，纳入稳定签名追踪会每轮漂移（误报刷屏）。owner 对自身私有记忆的写入 = 合法操作。
    EXEMPT_PATTERNS = ("memory/recent.md",)
    arts = [r for r in arts if not any(p in r.get("artifact", "") for p in EXEMPT_PATTERNS)]
    # 先定每个 artifact 的现行署名（全局最新一次捕获），再按席/会话过滤展示。
    # 反过来（先过滤再取最新）会拿本席旧行去比已被他席合法更新过的文件 ⇒ 假 FAIL（2026-11-20 修）。
    current, superseded = latest_per_artifact(arts)
    if a.seat:
        needle = a.seat.lower()
        current = [r for r in current if needle in str(r.get("authored_by_seat") or "").lower()]
    if a.session:
        current = [r for r in current if r.get("session_id") == a.session]
    ok = 0
    bad = 0
    by_seat = Counter()
    for r in current:
        art = r["artifact"]
        pref = str(r.get("file_sha256_prefix") or "")
        fp = os.path.join(BASE, art)
        seat = r.get("authored_by_seat") or ""
        if not os.path.isfile(fp):
            print("FAIL missing", art)
            bad += 1
            continue
        h = hashlib.sha256(open(fp, "rb").read()).hexdigest()
        match = bool(pref) and h.startswith(pref)
        print(("PASS" if match else "FAIL"), art, "prefix", pref, "now", h[:12],
              "seat", seat, "sid", r.get("session_id") or "")
        if match:
            ok += 1
            by_seat[seat or "?"] += 1
        else:
            bad += 1
    print(
        f"artifacts={len(current)} match={ok} fail={bad} "
        f"superseded={superseded} meta={len(rows) - len([r for r in rows if r.get('artifact')])}"
    )
    if by_seat:
        print("by_seat", " ".join("%s=%d" % kv for kv in sorted(by_seat.items())))
    if a.seat or a.session:
        print("filter", "seat=%s" % (a.seat or "-"), "session=%s" % (a.session or "-"))
    return 0 if current and bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
