#!/usr/bin/env python3
"""把 journal 里的逐请求 decode（带时间戳）与 30 秒宿主台账对齐，量化"宿主抢占 → decode"。

数据源：
  A) journalctl -u strata 的 `[strata] done: N tokens in S s (X tok/s) …, expert cache P% hit`
  B) /mnt/h/runbook/mce-forensics/forensics.log（每 30 秒：load、GPU 温度/功耗/利用率、宿主空闲/提交、vmmemWSL）
用法：python3 tools/strata-contention-join.py [--since "-2 hours"]
"""
from __future__ import annotations
import argparse, re, subprocess, datetime, pathlib, statistics as st

DONE = re.compile(r"(\w{3} \d{2} \d{2}:\d{2}:\d{2}).*\[strata\] done: (\d+) tokens in (\d+) s \(([\d.]+) tok/s\).*expert cache ([\d.]+)% hit")
SAMP = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) \|.*?load=([\d.]+) ([\d.]+) ([\d.]+) \|.*?GPU=([\d.]+), *([\d.]+) %, *([\d.]+) W, *([\d.]+) %,.*?HOSTFREE=(\d+) COMMIT=([\d.]+).*?VMMEM_WS=([\d.]+)")


def med(v):
    v = sorted(v); return v[len(v)//2] if v else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="-3 hours")
    a = ap.parse_args()
    try:
        raw = subprocess.run(["journalctl", "-u", "strata", "--since", a.since, "--no-pager"],
                             capture_output=True, timeout=120).stdout.decode("utf-8", "replace")
    except Exception as e:
        print("journalctl 失败:", e); return 1
    reqs = []
    for ln in raw.splitlines():
        m = DONE.search(ln)
        if not m:
            continue
        ts = datetime.datetime.strptime(f"{datetime.date.today().year} {m.group(1)}", "%Y %b %d %H:%M:%S")
        reqs.append({"t": ts, "gen": int(m.group(2)), "s": int(m.group(3)), "tps": float(m.group(4)), "hit": float(m.group(5))})

    samples = []
    p = pathlib.Path("/mnt/h/runbook/mce-forensics/forensics.log")
    if p.exists():
        for ln in p.read_text(encoding="utf-8", errors="replace").splitlines():
            m = SAMP.search(ln)
            if m:
                samples.append({"t": datetime.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"),
                                "load1": float(m.group(2)), "gpu_t": float(m.group(5)), "gpu_util": float(m.group(8)),
                                "gpu_w": float(m.group(7)), "hostfree_mb": int(m.group(9)), "vmws": float(m.group(11))})
    print(f"=== 宿主抢占 vs decode ===\n  逐请求 {len(reqs)} 条｜宿主采样 {len(samples)} 条")
    if not reqs:
        return 1
    allt = [r["tps"] for r in reqs]
    print(f"  decode 总体 p50 {med(allt):.1f} tok/s（min {min(allt):.1f} / max {max(allt):.1f}）")
    print(f"  命中率 p50 {med([r['hit'] for r in reqs]):.1f}%")
    if not samples:
        print("  ⚠️ 无宿主采样，跳过对齐"); return 0

    # 对齐：取请求时刻之前最近的一条采样
    joined = []
    for r in reqs:
        cand = [s for s in samples if s["t"] <= r["t"]]
        if not cand:
            continue
        s = cand[-1]
        if (r["t"] - s["t"]).total_seconds() > 120:
            continue
        joined.append({**r, **{k: s[k] for k in ("load1", "gpu_t", "gpu_util", "gpu_w", "hostfree_mb", "vmws")}})
    print(f"  可对齐 {len(joined)} 条\n")
    if len(joined) < 20:
        return 0

    def bucket(key, edges, label):
        print(f"  ── 按 {label} 分桶 ──")
        print(f"    {'区间':<16}{'n':>5}{'decode中位':>11}{'命中率中位':>11}{'生成长度中位':>13}")
        for lo, hi in zip(edges, edges[1:]):
            g = [j for j in joined if lo <= j[key] < hi]
            if len(g) < 5:
                continue
            print(f"    [{lo:>5},{hi:>5}) {len(g):>5}{med([x['tps'] for x in g]):>11.1f}"
                  f"{med([x['hit'] for x in g]):>11.1f}{med([x['gen'] for x in g]):>13}")
    bucket("load1", [0, 1, 2, 3, 4, 6, 8, 12, 100], "宿主 load(1min)")
    bucket("gpu_util", [0, 10, 25, 50, 75, 101], "GPU 利用率%")
    bucket("hostfree_mb", [0, 500, 1000, 2000, 4000, 100000], "宿主空闲内存 MB")
    bucket("vmws", [0, 20, 30, 35, 40, 60], "vmmemWSL 常驻 GiB")

    # 命中率与 load 的相关（说明"抢占也让命中率下降"这一间接路径）
    def spear(xs, ys):
        def rank(v):
            o = sorted(range(len(v)), key=lambda i: v[i]); r = [0.0]*len(v); i = 0
            while i < len(o):
                j = i
                while j+1 < len(o) and v[o[j+1]] == v[o[i]]: j += 1
                for k in range(i, j+1): r[o[k]] = (i+j)/2.0+1
                i = j+1
            return r
        rx, ry = rank(xs), rank(ys); n = len(xs)
        mx, my = sum(rx)/n, sum(ry)/n
        num = sum((p-mx)*(q-my) for p, q in zip(rx, ry))
        den = (sum((p-mx)**2 for p in rx)*sum((q-my)**2 for q in ry))**0.5
        return num/den if den else None
    print("\n  ── 秩相关 ──")
    for k, label in (("load1", "宿主 load"), ("gpu_util", "GPU 利用率"), ("hostfree_mb", "宿主空闲内存"), ("vmws", "vmmemWSL 常驻")):
        rho = spear([j[k] for j in joined], [j["tps"] for j in joined])
        print(f"    decode ~ {label:<14} ρ={rho:+.3f}")
    rho2 = spear([j["load1"] for j in joined], [j["hit"] for j in joined])
    print(f"    命中率 ~ 宿主 load      ρ={rho2:+.3f}   ← 抢占可通过命中率间接拖慢")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
