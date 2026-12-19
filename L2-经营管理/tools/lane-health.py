#!/usr/bin/env python3
"""27B lane（llama-kv-lanes, 8093）抖动检测 + 自愈。

2026-11-21 事故：lane 连续跑 19 小时、累计 CPU 34.8 CPU·h（189% 持续）、swap 10.7G，
8 token 请求要 30.5s；重启后 0.4s。这类抖动不会报错，只会让所有人变慢，必须机械发现。

判据（任一命中即判抖动）：
  A. 服务 swap > 2GiB
  B. 平均 CPU > 150% 且运行 > 1h（长时间满载 = 僵尸生成/换页打转）
  C. 8 token 探针墙钟 > 30s（正常 <2s）

动作：--fix 时 systemctl restart llama-kv-lanes，落 reports/lane-health.jsonl
用法：python3 tools/lane-health.py [--fix] [--json]
"""
import argparse, json, os, re, subprocess, sys, time, datetime

SVC = "llama-kv-lanes"
LOG = "reports/lane-health.jsonl"


def sh(cmd, timeout=60):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, timeout=timeout)
        return (r.stdout or b"").decode("utf-8", "replace").strip()
    except Exception:
        return ""


def service_stats():
    vals = sh("systemctl show -p MemoryCurrent -p MemorySwapCurrent -p ActiveEnterTimestamp -p CPUUsageNSec --value " + SVC).splitlines()
    vals = [v.strip() for v in vals]
    def num(i):
        try:
            return int(vals[i])
        except Exception:
            return 0
    mem, swap, cpu_ns = num(0), num(1), num(3)
    ts_txt = vals[2] if len(vals) > 2 else ""
    uptime_s = None
    if ts_txt:
        start_epoch = sh("date -d '%s' +%%s" % ts_txt)
        try:
            uptime_s = time.time() - int(start_epoch)
        except Exception:
            uptime_s = None
    return dict(mem_bytes=mem, swap_bytes=swap, uptime_s=uptime_s, cpu_seconds=cpu_ns / 1e9)


def probe():
    """curl 打 8093，返回墙钟秒（失败 -1）。"""
    out = sh("curl -s -o /dev/null -w '%{time_total}' --max-time 120 "
             "-H 'Content-Type: application/json' "
             "-d '{\"prompt\":\"OK\",\"max_tokens\":4,\"temperature\":0}' "
             "http://127.0.0.1:8093/v1/completions", timeout=140)
    try:
        return float(out.strip().split()[-1])
    except Exception:
        return -1.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fix", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    st = service_stats()
    swap_gib = (st["swap_bytes"] or 0) / 2**30
    uptime_h = (st["uptime_s"] or 0) / 3600
    cpu_pct = (st["cpu_seconds"] / st["uptime_s"] * 100) if st["uptime_s"] else 0
    p = probe()
    reasons = []
    if swap_gib > 2: reasons.append("swap %.1fG > 2G" % swap_gib)
    if uptime_h > 1 and cpu_pct > 150: reasons.append("avg cpu %.0f%% > 150%% (%.1fh)" % (cpu_pct, uptime_h))
    if p > 30: reasons.append("探针 %.1fs > 30s" % p)
    rec = dict(ts=time.time(), swap_gib=round(swap_gib, 2), uptime_h=round(uptime_h, 2),
               cpu_pct=round(cpu_pct, 1), probe_s=p, verdict="DEGRADED" if reasons else "OK", reasons=reasons)
    if reasons and a.fix:
        subprocess.run(["sudo", "-n", "systemctl", "restart", SVC], capture_output=True, timeout=180)
        time.sleep(20)
        rec["fix"] = "restarted"
        rec["probe_after_s"] = probe()
    os.makedirs("reports", exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    if a.json:
        print(json.dumps(rec, ensure_ascii=False))
    else:
        print("lane-health: %s ｜ swap %.1fG ｜ cpu %.0f%% ｜ uptime %.1fh ｜ 探针 %.1fs%s"
              % (rec["verdict"], swap_gib, cpu_pct, uptime_h, p,
                 (" ｜ " + "; ".join(reasons)) if reasons else ""))
        if reasons and not a.fix:
            print("  ⇒ 加 --fix 自动重启（或把它接进 2 小时巡检）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
