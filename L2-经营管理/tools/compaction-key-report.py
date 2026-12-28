#!/usr/bin/env python3
"""压缩专用 key 观测报告：三个数一次算完（只读）。

用法：
  python3 tools/compaction-key-report.py --since "2026-11-22 10:59:45"
  python3 tools/compaction-key-report.py --since "2026-11-22 10:59:45" --baseline-hours 24

三个数（VP 2026-11-22 定）：
  ① 每次压缩 usage（inputTokens / outputTokens）+ 累计次数
  ② 按 config/pricing.json 算实际花费，并给"若全 miss / 若全 hit"两个边界
     —— 缓存命中率没有真源，所以两个边界都给，不许只报一个当"实际"
  ③ compaction/end 的 error 分布（400 超窗 / 400 其它 / 429 / 500 / 超时 / 其它）
     并与 --baseline-hours 窗口对比，判断是否变化

口径纪律：
  · 只统计 provider 命中目标路由（默认 deepseek-compaction）的压缩，避免把本地压缩混进来
  · 时间一律取事件自带 time 字段，不用文件 mtime（mtime 会被后续写入刷新）
  · 金额=全估值，标注为"按 pricing.json 估算"，不当实测
"""
from __future__ import annotations

import glob
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

SESSIONS = os.path.expanduser("~/.dsh-02/sessions/*/session-*/session.v4.jsonl.zstd")
PRICING = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "pricing.json")


def parse_ts(s):
    """接受三种写法：'YYYY-MM-DD HH:MM:SS' / 'YYYY-MM-DD HH:MM' / 'YYYY-MM-DD'。

    2026-11-22 修正：原来只吃秒级格式，schedule 里写的 '2026-11-22 12:45' 直接抛
    ValueError 把整张采样表打断过一次（实测 13:06:15）。默认补 :00。
    """
    s = (s or "").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    raise SystemExit(f"--since 格式不对：{s!r}（要 'YYYY-MM-DD HH:MM[:SS]' 或 'YYYY-MM-DD'）")


def classify_error(err):
    e = (err or "").lower()
    if not e:
        return None
    if re.search(r"exceed|context size|n_ctx|too long|maximum context", e):
        return "400-超窗"
    if "429" in e or "rate limit" in e:
        return "429-限流"
    if "500" in e or "502" in e or "503" in e or "internal" in e:
        return "5xx"
    if "timeout" in e or "timed out" in e or "etimedout" in e:
        return "超时"
    if "400" in e:
        return "400-其它"
    if "401" in e or "403" in e or "invalid api key" in e or "unauthorized" in e:
        return "401/403-鉴权"
    return "其它"


def scan(since, until, provider_filter):
    ok, errs, provs = [], {}, {}
    files = glob.glob(SESSIONS)
    for p in files:
        try:
            raw = subprocess.run(["zstd", "-dc", p], stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, timeout=180).stdout
        except Exception:
            continue
        if b"compaction/" not in raw:
            continue
        sess = os.path.basename(os.path.dirname(p))
        for line in raw.splitlines():
            if b"compaction/" not in line:
                continue
            try:
                e = json.loads(line)
            except Exception:
                continue
            ty = e.get("type") or ""
            if not ty.startswith("compaction/"):
                continue
            t = e.get("time") or 0
            ts = datetime.fromtimestamp(t / 1000)
            if ts < since or ts > until:
                continue
            d = e.get("data") or {}
            if ty == "compaction/summary":
                prov = d.get("provider") or "(unknown)"
                provs[prov] = provs.get(prov, 0) + 1
                if provider_filter and prov != provider_filter:
                    continue
                u = d.get("usage") or {}
                ok.append({"ts": ts, "session": sess, "provider": prov, "model": d.get("model"),
                           "in": u.get("inputTokens"), "out": u.get("outputTokens"),
                           "maxTokens": d.get("maxTokens")})
            elif ty == "compaction/end":
                err = d.get("error")
                if err:
                    k = classify_error(err)
                    # 2026-11-22 15:47 修：原来不分 provider 全收 ⇒ 把 ollama/27b 的截断
                    # 算成 deepseek-compaction 的失败（实测 session-81aa8cef 两次 27b-64k 截断被误算）
                    prov_e = d.get("provider") or ""
                    if not prov_e:
                        e2 = str(err)
                        import re as _re
                        m2 = _re.search(r"summarization\s+([\w.-]+)/([\w.:-]+)", e2)
                        prov_e = f"{m2.group(1)}" if m2 else "(unknown)"
                    errs.setdefault(k, []).append({"ts": ts, "session": sess, "provider": prov_e,
                                                   "sample": err[:160]})
    return ok, errs, provs


def money(tokens_in_miss, tokens_in_hit, tokens_out, price):
    per = 1_000_000.0
    return {
        "全miss": (tokens_in_miss / per) * price["miss"] + (tokens_out / per) * price["out"],
        "全hit": (tokens_in_hit / per) * price["hit"] + (tokens_out / per) * price["out"],
    }


def main():
    ap = _UP()
    ap.add_argument("--since", required=True, help='"YYYY-MM-DD HH:MM:SS"（建议填服务重启时刻）')
    ap.add_argument("--until", default=None)
    ap.add_argument("--provider", default="deepseek-compaction")
    ap.add_argument("--model", default="deepseek-flash")
    ap.add_argument("--baseline-hours", type=float, default=24.0)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    since = parse_ts(a.since)
    until = parse_ts(a.until) if a.until else datetime.now()
    price = json.load(open(PRICING, encoding="utf-8"))["models"][a.model]["cny_per_million"]

    ok, errs, provs = scan(since, until, a.provider)
    errs_own = {k: [x for x in v if x.get("provider") in (a.provider, "", "(unknown)")]
                for k, v in errs.items()}
    errs_own = {k: v for k, v in errs_own.items() if v}
    n = len(ok)
    tin = sum(int(r["in"] or 0) for r in ok)
    tout = sum(int(r["out"] or 0) for r in ok)
    cost = money(tin, tin, tout, price)

    b_since = since - timedelta(hours=a.baseline_hours)
    b_ok, b_errs, b_provs = scan(b_since, since, None)
    b_n = sum(len(v) for v in b_errs.values())

    out = {
        "window": {"since": str(since), "until": str(until)},
        "provider_filter": a.provider,
        "① 压缩次数": n,
        "① 累计 inputTokens": tin,
        "① 累计 outputTokens": tout,
        "① 单次均值 input": (round(tin / n) if n else None),
        "② 花费_全miss_元": round(cost["全miss"], 4),
        "② 花费_全hit_元": round(cost["全hit"], 4),
        "② 计价真源": f"config/pricing.json deepseek-flash hit {price['hit']} / miss {price['miss']} / out {price['out']} 元每百万",
        "③ 切换后失败分布": {k: len(v) for k, v in errs_own.items()},
        "③ 切换后失败分布_全 provider（参考）": {k: len(v) for k, v in errs.items()},
        f"③ 基线（前 {a.baseline_hours:g}h）失败分布": {k: len(v) for k, v in b_errs.items()},
        "③ 基线条数": b_n,
        "provider 分布（切换后，未过滤）": provs,
        f"provider 分布（基线 {a.baseline_hours:g}h）": b_provs,
    }
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0

    print(f"观测窗口：{since} → {until:%Y-%m-%d %H:%M:%S}（只统计 provider={a.provider}）")
    print(f"① 压缩 {n} 次｜累计 input {tin:,} / output {tout:,}｜单次均值 input {out['① 单次均值 input'] or '-'}")
    print(f"② 花费（按 pricing.json 估算，非实测账单）：全 miss {cost['全miss']:.4f} 元 ｜ 全 hit {cost['全hit']:.4f} 元")
    print(f"③ 切换后失败分布（仅 {a.provider}）：{out['③ 切换后失败分布'] or '无失败'}")
    if errs and set(errs) != set(errs_own):
        print(f"   （其它 provider 的失败，不作本口径）：{out['③ 切换后失败分布_全 provider（参考）']}")
    print(f"③ 基线（前 {a.baseline_hours:g}h）：{out[f'③ 基线（前 {a.baseline_hours:g}h）失败分布'] or '无失败'}（共 {b_n} 条）")
    if provs:
        print(f"   provider 分布（切换后所有压缩，含未过滤）：{provs}")
    if b_provs:
        print(f"   provider 分布（基线）：{b_provs}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
