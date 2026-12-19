#!/usr/bin/env python3
"""infra-collector — 基础设施健康/性能/成本 单一真源采集器

总裁 2026-11-20 指令：健康检查手段必须与 DSH 资源看板同源，涵盖各资源健康/性能/成本。

唯一写者：本脚本（systemd timer 每 60s）
唯一真源：data/health/snapshot.json（当前快照）+ data/health/history.jsonl（趋势，仅追加）
读取方：① 我的巡检脚本 ② serve.py /api/infra-health ③ DSH 3081 资源看板（经 API_BASE=8300）

成本口径（诚实）：本地自托管资源无直接账单 → cost.cny_day = null 且 reason 写明；
                  远程 API（deepseek 等）按 token 记，单价无真源时 cost.cny_day = null。
禁止估算/编造金额。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
import urllib.request
import urllib.error
from datetime import datetime, timezone, timedelta

ROOT = "/home/cx/dptest"
OUT_DIR = os.path.join(ROOT, "data", "health")
SNAP = os.path.join(OUT_DIR, "snapshot.json")
HIST = os.path.join(OUT_DIR, "history.jsonl")
LLAMA_LOG = os.path.join(ROOT, "kv-lanes", "llama-128k.log")
TZ = timezone(timedelta(hours=8))

GEN_PAT = re.compile(r"eval time =\s*([\d.]+) ms /\s*(\d+) (?:runs|tokens).*?([\d.]+) tokens per second")
PRE_PAT = re.compile(r"prompt processing, n_tokens =\s*(\d+).*?t =\s*([\d.]+) s /\s*([\d.]+) tokens per second")


def now_iso():
    return datetime.now(TZ).strftime("%Y-%m-%dT%H:%M:%S%z")


def http_probe(url, timeout=3):
    t0 = time.time()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            r.read(256)
            code = r.status
        return {"health": "up", "http_code": code, "latency_ms": round((time.time() - t0) * 1000, 1)}
    except urllib.error.HTTPError as e:
        return {"health": "up" if e.code < 500 else "degraded", "http_code": e.code,
                "latency_ms": round((time.time() - t0) * 1000, 1)}
    except Exception as e:
        return {"health": "down", "http_code": None, "error": type(e).__name__,
                "latency_ms": round((time.time() - t0) * 1000, 1)}


def sh(cmd, timeout=5):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return p.stdout.strip()
    except Exception:
        return ""


def llama_perf(tail_lines=4000):
    """从 llama-server 日志尾部算 decode/prefill 速度（不额外占用推理槽）。"""
    if not os.path.exists(LLAMA_LOG):
        return {"available": False, "reason": "log-missing"}
    try:
        with open(LLAMA_LOG, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 3_000_000))
            chunk = f.read().decode("utf-8", "ignore")
    except Exception as e:
        return {"available": False, "reason": type(e).__name__}
    gens, pres, first_prog = [], [], {}
    sims, evict = [], 0
    for line in chunk.splitlines()[-tail_lines:]:
        if "eval time" in line:
            m = GEN_PAT.search(line)
            if m:
                gens.append(float(m.group(3)))
        if "f_sim_best = " in line:
            mm = re.search(r"f_sim_best = ([\d.]+)", line)
            if mm:
                sims.append(float(mm.group(1)))
        if "removing oldest entry" in line:
            evict += 1
        elif "prompt processing" in line:
            m = PRE_PAT.search(line)
            if m:
                pres.append((int(m.group(1)), float(m.group(2)), float(m.group(3))))
                tk = re.search(r"task (\d+) \| prompt processing", line)
                pg = re.search(r"progress = ([\d.]+)", line)
                if tk and pg:
                    first_prog.setdefault(tk.group(1), float(pg.group(1)))
    out = {"available": bool(gens or pres), "samples": {"decode": len(gens), "prefill": len(pres)}}
    if sims:
        ss = sorted(sims)
        out["prompt_cache"] = {
            "samples": len(ss),
            "sim_p10": round(ss[int(len(ss) * 0.1)], 3),
            "sim_p50": round(ss[len(ss) // 2], 3),
            "sim_gt70_pct": round(100.0 * sum(1 for v in ss if v > 0.7) / len(ss), 1),
            "evictions": evict,
            "note": "f_sim_best=llama 内部提示缓存与新请求的最佳前缀相似度；evictions=RAM 缓存被挤出的次数",
        }
    if first_prog:
        vals = list(first_prog.values())
        hit = sum(1 for v in vals if v > 0.5)
        out["kv_reuse"] = {
            "requests": len(vals),
            "reuse_pct": round(100.0 * hit / len(vals), 1),
            "cold_pct": round(100.0 * (len(vals) - hit) / len(vals), 1),
            "note": "起始 progress>0.5 视为快照命中（代理按指纹 save/restore KV）；≤0.3 视为冷启动全量预填",
        }
    if pres:
        big = [x for x in pres if x[0] >= 40000]
        out["prompt_profile"] = {
            "total": len(pres),
            "ge40k": len(big),
            "ge40k_pct": round(100.0 * len(big) / len(pres), 1),
            "max_tokens": max(x[0] for x in pres),
            "ge40k_avg_prefill_s": round(sum(x[1] for x in big) / len(big), 1) if big else None,
            "thresholds": {"ge40k_pct_warn": 10.0, "decode_p50_warn": 60.0, "prefill_s_warn": 20.0},
        }
    if gens:
        s = sorted(gens)
        out["decode_tps"] = {
            "p10": round(s[int(len(s) * 0.1)], 1),
            "p50": round(s[len(s) // 2], 1),
            "p90": round(s[int(len(s) * 0.9)], 1),
            "below_50_ratio": round(sum(1 for v in s if v < 50) / len(s), 3),
        }
    if pres:
        n, t, tps = pres[-1]
        out["last_prefill"] = {"n_tokens": n, "seconds": t, "tps": round(tps, 1)}
    return out



def _load_pricing():
    try:
        return json.load(open(os.path.join(ROOT, "config", "pricing.json"), encoding="utf-8"))
    except Exception:
        return {}


def _ur():
    """复用 tools/usage-report.py 里已有的聚合函数（不重写第二套）。"""
    import importlib.util
    spec = importlib.util.spec_from_file_location("vc_usage_report", os.path.join(ROOT, "tools", "usage-report.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def cursor_resource(days=14):
    """Cursor：官方 CSV + 本地 SDK + 订阅月费 + 官网单价 → 合并成一个资源条目。

    三段各自是既有能力，这里只做「接线与合并」，不再造第四套口径。
    等价成本 = 官方 token 结构（命中/新鲜输入/输出）× deepseek-flash 官网单价。
    """
    out = {"health": "unknown"}
    try:
        ur = _ur()
        off = ur.official_stats() or {}
        sdk = ur.sdk_usage(False) or {}
    except Exception as e:
        out["error"] = type(e).__name__
        return out

    odays = off.get("days") or {}
    sdays = sdk.get("days") or {}
    pr = (_load_pricing().get("models") or {}).get("deepseek-flash", {}).get("cny_per_million") or {}
    p_hit = float(pr.get("hit") or 0) / 1e6
    p_miss = float(pr.get("miss") or 0) / 1e6
    p_out = float(pr.get("out") or 0) / 1e6

    all_days = sorted(set(odays) | set(sdays))[-days:]
    per_day, tot = [], {"cached": 0, "fresh": 0, "out": 0, "events": 0, "cny": 0.0, "sdk": 0}
    for d in all_days:
        o = odays.get(d) or {}
        s2 = sdays.get(d) or {}
        cached = int(o.get("cached") or 0)
        fresh = int(o.get("fresh") or 0)
        ou = int(o.get("output") or 0)
        cny = cached * p_hit + fresh * p_miss + ou * p_out
        sdk_tok = int(s2.get("total") or 0)
        per_day.append({"date": d, "official": cached + fresh + ou, "cached": cached,
                        "fresh": fresh, "output": ou, "sdk": sdk_tok,
                        "coverage_pct": round(100.0 * sdk_tok / (cached + fresh + ou), 1) if (cached + fresh + ou) else None,
                        "equiv_cny": round(cny, 2)})
        tot["cached"] += cached; tot["fresh"] += fresh; tot["out"] += ou
        tot["events"] += int(o.get("events") or 0); tot["cny"] += cny; tot["sdk"] += sdk_tok

    official_tok = tot["cached"] + tot["fresh"] + tot["out"]
    # 订阅月费：真源 reports/cost/cost-ledger.jsonl（总裁裁定 RUL-BUDGET-COST-CHANGE-20261025-020023）
    sub_usd = None
    try:
        for line in open(os.path.join(ROOT, "reports", "cost", "cost-ledger.jsonl"), encoding="utf-8"):
            r = json.loads(line)
            if "cursor" in str(r.get("item", "")).lower() and r.get("period") == "monthly":
                sub_usd = r.get("amount_usd")
    except Exception:
        pass

    latest_equiv = per_day[-1]["equiv_cny"] if per_day else None
    out.update({
        "health": "up" if official_tok or tot["sdk"] else "degraded",
        "performance": {
            "window_days": len(per_day),
            "official_tokens": official_tok,
            "sdk_tokens": tot["sdk"],
            "coverage_pct": round(100.0 * tot["sdk"] / official_tok, 1) if official_tok else None,
            "hit_rate_pct": round(100.0 * tot["cached"] / (tot["cached"] + tot["fresh"]), 1) if (tot["cached"] + tot["fresh"]) else None,
            "events": tot["events"],
            "csv_files": len(off.get("files") or []),
            "csv_latest": off.get("latest"),
            "sdk_dbs": sdk.get("dbs"),
            "sdk_runs": sdk.get("runs"),
            "per_day": per_day[-5:],
        },
        "cost": {
            "equiv_cny_day": latest_equiv,
            "equiv_cny_window": round(tot["cny"], 2),
            "subscription_usd_month": sub_usd,
            "cny_day": None,
            "reason": "订阅制：已付月费而非按 token 计费；等价成本以 DP flash 官网价折算，人民币月费需汇率真源",
            "prices_source": "config/pricing.json + reports/deepseek-official.json",
            "subscription_source": "reports/cost/cost-ledger.jsonl",
        },
    })
    return out



def unit_block(unit, label, port, scope):
    """TSK-DEL-0384 C-A11：按 unit 声明作用域（user|global）查询状态。

    根因（VP 2026-11-20 实测，见 evidence/unit-scope-false-inactive-20261120.md）：
    旧实现一律 `systemctl --user is-active`，而 ollama/llama-kv-lanes 是系统级单元，
    --user 查系统单元恒报 'inactive' ⇒ 27B 后端在跑、快照却报"离线"（假离线）。
    且 --user 对"查不到的单元"与"没起的单元"输出完全相同（实测都是 inactive/rc=4），
    无法区分 ⇒ 本函数先查 LoadState：not-found ⇒ 'unknown'，禁止写成 'inactive'。
    """
    flag = " --user" if scope == "user" else ""
    load = sh(f"systemctl{flag} show -p LoadState --value {unit}") or "not-found"
    if load not in ("loaded", "loading", "reloading"):
        active = "unknown"                      # 该作用域里查不到 ⇒ unknown，不是 inactive
    else:
        active = sh(f"systemctl{flag} is-active {unit}")
        if active not in ("active", "inactive", "activating", "deactivating"):
            active = "unknown"
    return {"unit": unit, "label": label, "port": port, "scope": scope,
            "load_state": load, "active": active}


def machine_block():
    """机器口径（从 serve.py 迁来，收敛到唯一采集器：进程不再各自 shell 出去问）"""
    m = {}
    try:
        for line in open("/proc/meminfo", encoding="utf-8"):
            k = line.split(":")[0]
            if k in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree"):
                m[{"MemTotal": "memTotalMiB", "MemAvailable": "memAvailableMiB",
                   "SwapTotal": "_swapT", "SwapFree": "_swapF"}[k]] = int(line.split(":")[1].split()[0]) // 1024
        m["swapUsedMiB"] = (m.pop("_swapT", 0) - m.pop("_swapF", 0)) or 0
    except Exception:
        pass
    try:
        m["load"] = round(os.getloadavg()[0], 2)
    except Exception:
        pass
    try:
        g = subprocess.run(["/usr/lib/wsl/lib/nvidia-smi",
                            "--query-gpu=memory.total,memory.used,memory.free,utilization.gpu",
                            "--format=csv,noheader,nounits"], capture_output=True, timeout=20, text=True).stdout.strip()
        if g:
            v = [int(x) for x in g.replace(" ", "").split(",")[:4]]
            m["gpu"] = {"totalMiB": v[0], "usedMiB": v[1], "freeMiB": v[2], "utilPct": v[3] if len(v) > 3 else None}
    except Exception:
        pass
    try:
        txt = sh("ss -ltn")
        ports = set()
        for ln in txt.splitlines()[1:]:
            parts = ln.split()
            if len(parts) < 4:
                continue
            port = parts[3].rsplit(":", 1)[-1]
            if port.isdigit() and int(port) in (8093, 8310, 11434, 8300, 3080, 3081):
                ports.add(int(port))
        m["listening"] = sorted(ports)
    except Exception:
        pass
    return m


def model_block():
    return {
        "blob": "sha256-f5f1dd8920d417aac2718b0bda3403da274301efdd6760b4f0f4b864ff2ad57d",
        "sizeGiB": 15.7, "quant": "Q4_K_M", "params": "27.3B",
        "note": "ollama 的 7 个 27b tag 全部指向同一 blob —— 只有一个模型",
        "loadedBy": "llama.cpp（kv-lanes,8093）；ollama(11434) 侧未加载",
    }



def lane_rewind_block():
    """代理侧 lane 换入换出的真实结果：命中/回退/无快照各自的次数（近 2 小时）。"""
    j = sh("journalctl --user -u llm-proxy --since '2 hours ago' --no-pager", timeout=25)
    return {
        "restored": len(re.findall(r"restore lane=\S+ n_restored=", j)),
        "restore_fail": len(re.findall(r"restore lane=\S+ FAIL", j)),
        "save_ok": len(re.findall(r"save prev=\S+ n_saved=", j)),
        "save_fail": len(re.findall(r"save prev=\S+ FAIL", j)),
        "rewind_risk": len(re.findall(r"rewind_risk", j)),
        "cold_no_snapshot": len(re.findall(r"cold \(no snapshot\)", j)),
        "window_hours": 2,
        "note": "rewind_risk = 本次提示比快照短（压缩/裁剪后回退）⇒ 快照失效，必然全量重算",
    }


def services_block():
    """进程口径：谁在跑、吃多少（原来 serve.py 每次请求去 ps，现在只在采集器里做一次）"""
    out = []
    txt = sh("ps -eo pid,pcpu,rss,args")
    for line in txt.splitlines()[1:]:
        parts = line.split(None, 3)
        if len(parts) < 4:
            continue
        pid, cpu, rss, args = parts[0], parts[1], parts[2], parts[3]
        if not rss.isdigit():
            continue
        if "llama-server" in args:
            name = "kv-lanes(27B,8093)" if "--port 8093" in args else "llama-server(其它)"
        elif "llm-proxy/proxy.py" in args:
            name = "llm-proxy(8310)"
        else:
            continue
        out.append({"name": name, "pid": int(pid), "cpuPct": float(cpu),
                    "rssMiB": round(int(rss) / 1024, 1)})
    return out


def usage_block():
    """用量口径：看 llm-proxy 的 [lane] request，不看 ss 连接数"""
    j = sh("journalctl --user -u llm-proxy --since '10 min ago' --no-pager", timeout=20)
    reqs = [ln for ln in j.splitlines() if "[lane] request" in ln]
    return {"proxyRequests10m": len(reqs),
            "lastModel": reqs[-1].split("model=")[-1].strip() if reqs else None,
            "note": "『有没有人在用』看这里，不要看 ss 连接数（代理是请求-返回-断开）"}


def collect():
    snap = {"ts": now_iso(), "schema": "infra-health/v1", "resources": {}}
    r = snap["resources"]

    # ── DSH Web（3081）──
    d = http_probe("http://127.0.0.1:3081/")
    d["unit"] = "dsh-02-web.service"
    d["restarts"] = int(sh("systemctl --user show -p NRestarts --value dsh-02-web.service") or 0)
    mem = sh("cat /sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service/app.slice/dsh-02-web.service/memory.current 2>/dev/null")
    d["performance"] = {"restarts_total": d.pop("restarts"), "latency_ms": d.get("latency_ms"),
                        "rss_mb": round(int(mem) / 1048576, 1) if mem.isdigit() else None}
    d["cost"] = {"cny_day": 0.0, "reason": "自托管本地进程，无直接账单"}
    r["dsh-web"] = d

    # ── reviews-site（8300）──
    v = http_probe("http://127.0.0.1:8300/api/summary")
    tb = os.path.join(ROOT, "reviews-site", "data", "task-board.json")
    age_h = None
    if os.path.exists(tb):
        age_h = round((time.time() - os.path.getmtime(tb)) / 3600, 1)
    v["performance"] = {"latency_ms": v.get("latency_ms"), "taskboard_age_h": age_h}
    v["cost"] = {"cny_day": 0.0, "reason": "自托管本地进程，无直接账单"}
    r["reviews-site"] = v

    # ── llama-27b（8093）──
    l = http_probe("http://127.0.0.1:8093/health")
    l["performance"] = llama_perf()
    l["cost"] = {"cny_day": 0.0, "tokens_day": None, "reason": "本地推理，电费/折旧未计量；tokens 见 usage"}
    r["llama-27b"] = l

    # ── ollama（11434）──
    o = http_probe("http://127.0.0.1:11434/api/tags")
    o["performance"] = {"latency_ms": o.get("latency_ms")}
    o["cost"] = {"cny_day": 0.0, "reason": "自托管本地进程，无直接账单"}
    r["ollama"] = o

    # ── Cursor（官方 CSV + 本地 SDK + 订阅月费，合并同口径）──
    r["cursor"] = cursor_resource()

    # ── 远程 API 用量（token 量，不编造金额）──
    try:
        with urllib.request.urlopen("http://127.0.0.1:8300/api/usage", timeout=5) as resp:
            usage = json.loads(resp.read().decode("utf-8"))
        prov = usage.get("byProvider") or usage.get("providers") or []
        rows = []
        for p in prov if isinstance(prov, list) else []:
            rows.append({"provider": p.get("provider") or p.get("name"),
                         "requests": p.get("requests"),
                         "in": p.get("inputTokens") or p.get("in"),
                         "out": p.get("outputTokens") or p.get("out")})
        # 成本真源：reports/deepseek-official.json（官网价抓取）+ config/pricing.json
        off = {}
        try:
            off = json.load(open(os.path.join(ROOT, "reports", "deepseek-official.json"), encoding="utf-8"))
        except Exception:
            pass
        keys = off.get("keys") or {}
        today = datetime.now(TZ).strftime("%Y%m%d")
        day_cost = {}
        for acct, blk in keys.items():
            d = ((blk.get("days") or {}).get(today) or {})
            if d.get("cost") is not None:
                day_cost[acct] = round(float(d["cost"]), 2)
        r["remote-api"] = {"health": "up", "performance": {"providers": len(rows)},
                           "cost": {"cny_day": round(sum(day_cost.values()), 2) if day_cost else None,
                                    "by_account": day_cost,
                                    "prices_source": "reports/deepseek-official.json",
                                    "reason": None if day_cost else "官方抓取文件当日无成本行",
                                    "tokens": rows[:8]}}
    except Exception as e:
        r["remote-api"] = {"health": "unknown", "error": type(e).__name__,
                           "cost": {"cny_day": None, "tokens": []}}

    snap["machine"] = machine_block()
    # C-A11：scope 是 unit 的声明作用域（user|global），按它查，不再一律 --user
    snap["units"] = [unit_block(u, lab, port, scope)
                     for u, lab, port, scope in (("llama-kv-lanes.service", "kv-lanes", 8093, "global"),
                                                 ("ollama.service", "ollama", 11434, "global"),
                                                 ("cog-reviews.service", "reviews-site", 8300, "user"),
                                                 ("dsh-02-web.service", "dsh-web", 3081, "user"))]
    snap["lane_switch"] = lane_rewind_block()
    snap["services"] = services_block()
    snap["usage"] = usage_block()
    _l27 = snap["resources"]["llama-27b"].get("performance") or {}
    _d = (_l27.get("decode_tps") or {})
    snap["perf"] = ({"source": "measured", "model": "qwen3.8:27b-128k",
                     "tokPerSec": _d.get("p50"), "p10": _d.get("p10"), "p90": _d.get("p90"),
                     "samples": (_l27.get("samples") or {}).get("decode"),
                     "note": "decode p50 取自 llama-server 自身 timing 日志（不额外占推理槽）",
                     "lastPrefill": _l27.get("last_prefill")}
                    if _d.get("p50") else {"source": "not measured", "model": "qwen3.8:27b-128k",
                                            "note": "日志中无 eval timing 行"})
    snap["model"] = model_block()
    try:
        dc = json.load(open(os.path.join(ROOT, "data", "strata-decommission.json"), encoding="utf-8"))
        snap["decommission"] = {"strata": {"status": dc.get("status"), "ruling": dc.get("ruling")}}
    except Exception:
        snap["decommission"] = {"strata": {"status": "unknown"}}
    snap["rules"] = [
        "27B 只有一份权重；8093（llama.cpp）在用，11434（ollama）侧未加载",
        "『有没有人在用』看 llm-proxy 的 [lane] request 计数，不看 ss 连接数",
        "本地资源成本 = 0（无直接账单）；远程 API 按 reports/deepseek-official.json 官方账单",
        "Cursor 为订阅制：等价成本 = 官方 token 结构 × DP flash 官网价；人民币月费需汇率真源",
    ]
    snap["summary"] = {
        "total": len(r),
        "down": [k for k, v in r.items() if v.get("health") == "down"],
        "degraded": [k for k, v in r.items() if v.get("health") == "degraded"],
    }
    return snap


HIST_MAX_BYTES = 20 * 1024 * 1024   # 单文件上限 20MB（VP 0384 硬条件②）
HIST_KEEP_DAYS = 7                 # 保留 ≤7 天


def _parse_ts(s):
    try:
        return datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=TZ)
    except Exception:
        return None


def rotate_history_lines(lines, now=None):
    """纯函数：按 7 天窗口裁剪，再按字节上限从旧到新丢（保留最新）。
    返回 (kept_lines, dropped_count)。可单测，不碰文件系统。"""
    now = now or datetime.now(TZ)
    cutoff = now - timedelta(days=HIST_KEEP_DAYS)
    kept, dropped = [], 0
    for ln in lines:
        ln = ln.rstrip("\n")
        if not ln.strip():
            continue
        try:
            rec = json.loads(ln)
            ts = _parse_ts(str(rec.get("ts") or ""))
        except Exception:
            ts = None
        if ts is not None and ts < cutoff:
            dropped += 1
            continue
        kept.append(ln)
    size = sum(len(x.encode("utf-8")) + 1 for x in kept)
    while size > HIST_MAX_BYTES and kept:
        size -= len(kept[0].encode("utf-8")) + 1
        kept.pop(0)
        dropped += 1
    return kept, dropped


def rotate_history(path):
    """按人读转策略轮转 history.jsonl；返回 {'before':n,'after':m,'dropped':d}。"""
    if not os.path.exists(path):
        return {"before": 0, "after": 0, "dropped": 0}
    with open(path, encoding="utf-8") as f:
        lines = f.readlines()
    kept, dropped = rotate_history_lines(lines)
    if dropped:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("\n".join(kept) + ("\n" if kept else ""))
        os.replace(tmp, path)
    return {"before": len(lines), "after": len(kept), "dropped": dropped}


def main():
    import _cli
    _cli.parse_args(prog="tools/infra-collector.py", description="基础设施快照采集（timer 驱动；写快照 JSON + 历史）")
    os.makedirs(OUT_DIR, exist_ok=True)
    snap = collect()
    tmp = SNAP + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=2)
    os.replace(tmp, SNAP)
    rot = rotate_history(HIST)
    if rot.get("dropped"):
        print(json.dumps({"history_rotated": rot}, ensure_ascii=False))
    line = {"ts": snap["ts"], "summary": snap["summary"],
            "llama": snap["resources"]["llama-27b"].get("performance", {}).get("decode_tps"),
            "taskboard_age_h": snap["resources"]["reviews-site"]["performance"].get("taskboard_age_h")}
    with open(HIST, "a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")
    print(json.dumps(snap["summary"], ensure_ascii=False))
    # ★ 2026-11-29T16:0x：同一族 —— **"有服务 down"是有发现（3），不是没跑成（1）**。
    #   rc 阶梯：0 绿 / 3 有发现 / 20 真缺陷。单元用 SuccessExitStatus=3 放行"有发现"。
    return 0 if not snap["summary"]["down"] else 3


if __name__ == "__main__":
    raise SystemExit(main())
