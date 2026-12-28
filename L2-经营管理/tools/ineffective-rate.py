#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""无效调用率（总裁 2026-11-26 指标：控制到 5% 以内）。

两个 KPI，分开算，不许混（混了就会用"占比小"掩盖"钱多"）：
  K1 无效调用率 = (失败调用 + 返工冗余) / 总调用          目标 ≤5%
  K2 无效轮次率 = (空转轮 + 无动作唤醒轮) / 总轮次        目标 ≤5%
     空转轮     = 该轮 0 次工具调用且输出 <250 tokens（用一大坨上下文换一句"知道了"）
     无动作唤醒轮 = 该轮是定时/小脑唤醒且 0 次工具调用（醒来没干活）

用法：
  python3 tools/ineffective-rate.py --from 2026-11-23 --to 2026-11-26
  python3 tools/ineffective-rate.py --from ... --to ... --json
退出码：0 两个 KPI 全达标 / 1 有超标（可直接进门禁）
"""

import collections, datetime, glob, hashlib, json, os, subprocess
# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GLOBS = ["/home/cx/.dsh-02/sessions/**/session*.jsonl.zstd", "/home/cx/.dsh/sessions/**/session*.jsonl.zstd"]
TASK_RE = __import__("re").compile(r"TSK-[A-Z]+-[0-9]{3,}")
WAKE_RE = __import__("re").compile(r"【小脑】|SCHEDULE REMINDER|reminder_prompt|定时巡检|任务到期")
TARGET = 5.0
MIN_CALLS = 200      # 最小样本：少于这个数的调用不判定（防误伤小席）
MIN_TURNS = 30


def clones():
    d = json.load(open(os.path.join(ROOT, "config/agnet/clones.json"), encoding="utf-8"))
    return {((c.get("sid_current") or "").replace("session-", "")): (c.get("seat") or "?", c.get("clone_id") or "?")
            for c in (d.get("clones") or []) if c.get("sid_current")}


def day_of(ts):
    return datetime.datetime.fromtimestamp(ts / 1000, datetime.timezone.utc).strftime("%Y-%m-%d")


def main():
    ap = _UP()
    ap.add_argument("--from", dest="dfrom", required=True)
    ap.add_argument("--to", dest="dto", required=True)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    cmap = clones()
    agg = collections.defaultdict(lambda: collections.Counter())
    for g in GLOBS:
        for p in sorted(glob.glob(g, recursive=True)):
            if ".bak" in os.path.basename(p):
                continue
            sid = os.path.basename(os.path.dirname(p)).replace("session-", "")
            seat, clone = cmap.get(sid, ("(未登记)", "?"))
            try:
                raw = subprocess.run(["zstd", "-dc", p], capture_output=True, timeout=180).stdout
            except Exception:
                continue
            cur = "(未归属)"
            turn_calls = collections.Counter()
            turn_out = {}
            turn_wake = {}
            turn_task = {}
            seen = collections.Counter()
            for line in raw.splitlines():
                if b"tool/" not in line and b"assistant" not in line and b"user/message" not in line:
                    continue
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                t = o.get("type"); d = o.get("data") or {}
                ts = o.get("time") or 0
                if isinstance(ts, str):
                    try:
                        ts = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp() * 1000
                    except Exception:
                        ts = 0
                day = day_of(ts) if ts else ""
                if not (a.dfrom <= day <= a.dto):
                    continue
                if t == "user/message":
                    txt = json.dumps(d, ensure_ascii=False)[:6000]
                    m = TASK_RE.search(txt)
                    if m:
                        cur = m.group(0)
                    turn = d.get("turn") or 0
                    turn_task[(seat, clone, turn)] = cur
                    if WAKE_RE.search(txt):
                        turn_wake[(seat, clone, turn)] = 1
                    continue
                if t == "tool/call":
                    turn_calls[(seat, clone, d.get("turn") or 0)] += 1
                    agg[(seat, clone)]["calls"] += 1
                    args = str(d.get("arguments") or "")
                    if len(args) > 20:
                        seen[(d.get("name") or "?", hashlib.md5(args.encode()).hexdigest())] += 1
                    continue
                if t == "tool/result":
                    msg = d.get("message") or {}
                    txt = json.dumps(msg, ensure_ascii=False)[:2000].lower()
                    if msg.get("isError") is True or '"iserror": true' in txt or "permission denied" in txt \
                       or "traceback (most recent call last)" in txt:
                        agg[(seat, clone)]["errors"] += 1
                    continue
                if t == "assistant/message":
                    u = d.get("usage") or {}
                    turn = d.get("turn") or 0
                    turn_out[(seat, clone, turn)] = int(u.get("outputTokens") or 0)
            # 轮次判定
            keys = set(turn_out) | set(turn_calls)
            for (s2, c2, turn) in keys:
                calls = turn_calls.get((s2, c2, turn), 0)
                out = turn_out.get((s2, c2, turn), 0)
                agg[(s2, c2)]["turns"] += 1
                if calls == 0:
                    if turn_wake.get((s2, c2, turn)):
                        agg[(s2, c2)]["wake_nop"] += 1
                    elif out and out < 250:
                        agg[(s2, c2)]["idle"] += 1
            for (nm, h), n in seen.items():
                if n >= 3:
                    agg[(seat, clone)]["repeat"] += n - 1

    rows = []
    for (seat, clone), v in agg.items():
        k1 = (v["errors"] + v["repeat"]) / v["calls"] * 100 if v["calls"] else 0
        k2 = (v["idle"] + v["wake_nop"]) / v["turns"] * 100 if v["turns"] else 0
        rows.append({"ag": seat, "clone": clone, "calls": v["calls"], "turns": v["turns"],
                     "errors": v["errors"], "repeat": v["repeat"],
                     "idle": v["idle"], "wake_nop": v["wake_nop"],
                     "k1": round(k1, 2), "k2": round(k2, 2),
                     "sample_ok": v["calls"] >= MIN_CALLS and v["turns"] >= MIN_TURNS,
                     "pass": (k1 <= TARGET and k2 <= TARGET)
                             if (v["calls"] >= MIN_CALLS and v["turns"] >= MIN_TURNS) else True})
    rows.sort(key=lambda r: -(r["k1"] + r["k2"]))
    data = {"range": [a.dfrom, a.dto], "target": TARGET, "rows": rows}
    json.dump(data, open(os.path.join(ROOT, "reports/usage/ineffective.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    if a.json:
        print(json.dumps(data, ensure_ascii=False))
    else:
        print("  无效调用率（目标 ≤%.0f%%）  %s ~ %s" % (TARGET, a.dfrom, a.dto))
        print("  %-14s %-11s %7s %7s %7s %7s %7s %7s %5s" %
              ("AG", "分身", "K1无效调用", "K2无效轮", "调用", "轮次", "失败", "空转/守夜", "判定"))
        for r in rows[:10]:
            print("  %-14s %-11s %6.1f%% %6.1f%% %7d %7d %7d %7d %5s" %
                  (r["ag"], r["clone"], r["k1"], r["k2"], r["calls"], r["turns"], r["errors"],
                   r["idle"] + r["wake_nop"], ("样本不足" if not r.get("sample_ok", True) else ("✅" if r["pass"] else "❌"))))
        bad = [r for r in rows if not r["pass"]]
        print("  超标 %d 席 / 共 %d 席" % (len(bad), len(rows)))
    raise SystemExit(0 if all(r["pass"] for r in rows) else 1)


if __name__ == "__main__":
    main()
