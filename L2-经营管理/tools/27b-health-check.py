#!/usr/bin/env python3
"""27B 统一后端健康巡检（陈小九，2026-11-19）
判据来自 docs/05-design/27B统一后端_不卡死保证_V1.md：
  G1 不丢请求（429=0）  G2 不因超时被杀  G3 每会话有终态  G5 吞吐 >= 32 tok/s
输出一行结论 + 落 reports/monitor/27b-health.jsonl；异常时退出码 1。
"""
import json, os, re, subprocess, sys, time, glob
from g5_completed import completed_task_stats, G5_MIN_COMPLETED   # 0362=A 完成态分位数

import _cli   # PB-006: --help exit 0 零副作用（timer 驱动，本工具无参数）
_cli.parse_args(prog="tools/27b-health-check.py",
                description="27B 统一后端健康巡检（写 reports/monitor/27b-health.jsonl + STREAK）")

def run(cmd, **kw):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=kw.get("t", 20)).stdout
    except Exception:
        return ""

def journal(since, unit="llm-proxy"):
    return run(["journalctl", "--user", "-u", unit, "--since", since, "--no-pager"], t=25)

out = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
out["dsh_active"] = run(["systemctl", "--user", "is-active", "dsh-02-web.service"]).strip()
out["dsh_restarts"] = int((run(["systemctl", "--user", "show", "-p", "NRestarts", "--value", "dsh-02-web.service"]).strip() or "0") or 0)
out["kvlanes_active"] = run(["systemctl", "is-active", "llama-kv-lanes.service"]).strip()
env = run(["systemctl", "--user", "show", "llm-proxy.service", "-p", "Environment", "--value"])
out["inflight"] = int((re.search(r"MAX_INFLIGHT=(\d+)", env) or [0, 0])[1] or 0)
out["wait_sec"] = int((re.search(r"INFLIGHT_WAIT_SEC=(\d+)", env) or [0, 0])[1] or 0)

log5 = journal("5 min ago")
out["http_429_5m"] = len(re.findall(r"\b429\b|busy", log5))
out["client_gone_5m"] = log5.count("BrokenPipe")
# 2026-11-24 CTO/DP（VP 04:02 建议）：G2 只报"有人跑了"没法追责 —— 代理侧已在
# 「sse client gone」里带 lane/model/ua/elapsed，这里解析成归因明细（最多 10 条）。
_gone = []
for _ln in log5.splitlines():
    if "sse client gone" not in _ln and "sse client write OSError" not in _ln:
        continue
    if "BrokenPipe" not in _ln and "OSError" not in _ln:
        continue
    _m = re.search(r"sse client gone (\w+)", _ln) or re.search(r"sse client write OSError", _ln)
    _lane = (re.search(r"lane=(\S+)", _ln) or [None, "-"])[1]
    _model = (re.search(r"model=(\S+)", _ln) or [None, "-"])[1]
    _ua = (re.search(r"ua=(.+?) (?:elapsed|->)", _ln) or [None, "-"])[1]
    _el = (re.search(r"elapsed=([0-9.\-]+)s", _ln) or [None, None])[1]
    _t = _ln.split()[0:3]
    _gone.append({"at": " ".join(_t), "kind": _m.group(1) if _m and _m.groups() else "write-error",
                  "lane": _lane, "model": _model, "ua": _ua.strip(), "elapsed_s": _el})
out["client_gone_detail"] = _gone[-10:]
out["requests_10m"] = journal("10 min ago").count("[lane] request")

LOG_PATH = "/home/cx/dptest/kv-lanes/llama-128k.log"

tail = run(["tail", "-1", LOG_PATH]).strip()
m = re.search(r"tg =\s*([0-9.]+) t/s", tail)
out["tok_per_sec"] = float(m.group(1)) if m else None
# 2026-11-20 02:45 CTO：口径钉死 + 新鲜度保护
# 口径事实：tok_per_sec = llama-server 日志【最后一行】里【单个任务】的 tg（累计生成速率），
#   不含 prefill、不含排队等待、也不是多请求聚合 —— 它是"一条请求的生成阶段快照"。
# 缺陷1（新鲜度）：空闲时 tail -1 是上一个任务收尾时的旧行，没有时间戳可比 ⇒ 会把几分钟前的数当成"当前吞吐"。
#   修法：用日志 mtime 判新鲜度，超过 5 分钟标 tok_stale=true，G5 一律不判。
# 缺陷2（滞后）：累计 tg 对"正在变慢"的任务反应慢；同时取 tg_3s（最近 3 秒窗口）作参考。
# 2026-11-20 03:02 CTO：记录尾行所属 task id —— 日志没有墙钟，只有 task 序号；
# 不记 id 就无法把"某次采样"与"某个任务"对齐，今晚 VP 与我据此各推了一个时间点，都无法验证。
mt = re.search(r"task (\d+) \|", tail)
out["log_task_id"] = int(mt.group(1)) if mt else None
m3 = re.search(r"tg_3s =\s*([0-9.]+) t/s", tail)
out["tok_per_sec_3s"] = float(m3.group(1)) if m3 else None
try:
    age = time.time() - os.path.getmtime(LOG_PATH)
except Exception:
    age = None
out["tok_log_age_sec"] = int(age) if age is not None else None
out["tok_stale"] = bool(age is not None and age > 300)
out["gpu"] = run(["/usr/lib/wsl/lib/nvidia-smi", "--query-gpu=memory.used,memory.free", "--format=csv,noheader,nounits"], t=25).strip()
# ★★ 2026-12-01T09:4x（陈方弦 §三 两条判据缺口，我只做**测量**不做裁定）：
#   ① 现盘 OK 时 GPU 已用 23867/24564 MiB ⇒ **空闲仅 272 MiB（1.1%）**，而 verdict=OK
#      ⇒ 判据只看"窗口内计数"（429/5m、client_gone/5m、请求/10m），**不测余量**
#      ⇒ 立："**窗口内没出事"与"现在还能承受一次"是两个判据**；只报前者，会把每次事故都变成"首次发现"
#   ② inflight=2 wait=3600s 而 client_gone/5m=0 ⇒ G2 测的是"客户端走没走"，不是"服务是否及时"
#      ⇒ 立："用『客户端是否放弃』代替『服务是否及时』，会把『用户无限耐心』误判成『服务健康』"
#   ★ 我这一版**只把这些量单独落成字段并印出来**（测量），**不改 verdict** ——
#     判据要不要把它们纳入告警，属执行席/裁定，不由我当场定。
out["gpu_used_mb"] = out["gpu_free_mb"] = out["gpu_free_pct"] = None
try:
    _p = [x.strip() for x in out["gpu"].split(",")]
    if len(_p) >= 2:
        _u, _f = int(_p[0]), int(_p[1])
        out["gpu_used_mb"], out["gpu_free_mb"] = _u, _f
        out["gpu_free_pct"] = round(100.0 * _f / max(_u + _f, 1), 1)
except Exception:
    pass
# 等待时长：已有 wait_sec；再加一格"是否超过 10 分钟"（只作可读提示，不参与 verdict）
try:
    out["wait_over_10m"] = bool(out.get("wait_sec") and float(out["wait_sec"]) > 600)
except Exception:
    out["wait_over_10m"] = None
out["mem_available_mb"] = None
try:
    for line in open("/proc/meminfo", encoding="utf-8"):
        if line.startswith("MemAvailable"):
            out["mem_available_mb"] = int(line.split()[1]) // 1024
except Exception:
    pass

# 判据
bad = []
if out["dsh_active"] != "active": bad.append("DSH 非 active")
if out["kvlanes_active"] != "active": bad.append("kv-lanes 非 active")
if out["http_429_5m"] > 0: bad.append(f"G1 有 429×{out['http_429_5m']}")
if out["client_gone_5m"] > 2:
    _d = out.get("client_gone_detail") or []
    _s = "; ".join(f"{x['lane']}/{x['model']}/ua={x['ua']}/等{x['elapsed_s']}s" for x in _d[-3:]) or "无归因字段（旧格式）"
    bad.append(f"G2 客户端放弃×{out['client_gone_5m']}｜最近：{_s}")
# G5 最小样本量保护（CTO 2026-11-20：阈值 32 tok/s 不动，只修统计口径）
# 实证（269 样本/24h）：G5 共 27 次 WARN（10%），其中 6 次 requests_10m<=2 且 gone=0
# —— 10 分钟窗口只有 1~2 个请求时，一个长 prompt 的慢首 token 就把窗口均值拉到 21~22，
# 判「吞吐低」是统计错误（池中位 51.9 说明本身正常），会与 GRV 一样沦为噪音。
MIN_REQ_FOR_G5 = 5
# 0362=A（总裁 2026-11-22）：主判据改为**完成态分位数**；尾行口径只作兜底与对照。
_g5c = completed_task_stats(LOG_PATH)
out["g5_completed"] = _g5c
if _g5c.get("ok") and _g5c.get("completed_n", 0) >= G5_MIN_COMPLETED:
    out["g5_basis"] = "completed-turns"
    out["g5_sample"] = "OK"
    if _g5c.get("tg_p50") is not None and _g5c["tg_p50"] < 32:
        bad.append(f"G5 吞吐低 P50 {_g5c['tg_p50']}（完成态 {_g5c['completed_n']} 次 / P90 {_g5c.get('tg_p90')}）")
else:
    out["g5_basis"] = "legacy-tail"
    out["g5_sample"] = "INSUFFICIENT_COMPLETED" if _g5c.get("ok") else "NO_COMPLETED_TASK"
    out["g5_sample_note"] = (f"完成态仅 {_g5c.get('completed_n')} 次（<{G5_MIN_COMPLETED}），本样本不判吞吐；"
                             f"进行中 task {_g5c.get('in_progress_task_id')} 不计入")
    # 兜底：老口径仍记录，但**不因单次在跑 turn 就告警**
    if out["tok_per_sec"] and out["tok_per_sec"] < 32:
        if out.get("tok_stale"):
            out["g5_sample_note"] += f"｜尾行 tok={out['tok_per_sec']} 且日志已 {out['tok_log_age_sec']}s 未更新"
        elif out["requests_10m"] >= MIN_REQ_FOR_G5:
            out["g5_legacy_would_warn"] = True
        else:
            out["g5_sample_note"] += f"｜10m 仅 {out['requests_10m']} 请求（<{MIN_REQ_FOR_G5}）"
if out["mem_available_mb"] is not None and out["mem_available_mb"] < 3000: bad.append(f"内存紧张 {out['mem_available_mb']}MB")
out["verdict"] = "OK" if not bad else "WARN"
out["problems"] = bad

# ── 0-token 告警通道：连续 2 次同项 WARN ⇒ 写小脑监视源，由小脑唤醒 VP（平时不烧 token）──
TRIGGER = "/home/cx/dptest/reports/monitor/27b-health-trigger.json"
STREAK = "/home/cx/dptest/reports/monitor/27b-health-streak.json"
kinds = sorted({p.split()[0] for p in bad})           # 只取问题种类（G1/G2/G5/DSH/kv-lanes/内存）
try:
    prev = json.load(open(STREAK, encoding="utf-8"))
except Exception:
    prev = {}
streak = {}
for k in kinds:
    streak[k] = int(prev.get("streak", {}).get(k, 0)) + 1
out["streak"] = streak
sustained = sorted(k for k, v in streak.items() if v >= 2)
json.dump({"streak": streak, "ts": out["ts"]}, open(STREAK, "w", encoding="utf-8"))
if sustained:
    json.dump({"ts": out["ts"], "verdict": "WARN", "problem_kinds": sustained,
               "detail": bad, "streak": {k: streak[k] for k in sustained}},
              open(TRIGGER, "w", encoding="utf-8"), ensure_ascii=False)
    out["woke_cerebellum"] = True
else:
    out["woke_cerebellum"] = False
    # 恢复：清空 kinds（摘要返回 None ⇒ 不产生事件；也不会叫醒任何人）
    try:
        json.dump({"ts": out["ts"], "verdict": "OK", "problem_kinds": []},
                  open(TRIGGER, "w", encoding="utf-8"), ensure_ascii=False)
    except Exception:
        pass

os.makedirs("/home/cx/dptest/reports/monitor", exist_ok=True)
with open("/home/cx/dptest/reports/monitor/27b-health.jsonl", "a", encoding="utf-8") as f:
    f.write(json.dumps(out, ensure_ascii=False) + "\n")

print(f"[27b-health] {out['verdict']} cascade={'YES' if out.get('woke_cerebellum') else 'no'}  "
      f"tok/s={out['tok_per_sec']} 27B请求/10m={out['requests_10m']} "
      f"429/5m={out['http_429_5m']} 客户端放弃/5m={out['client_gone_5m']} "
      f"inflight={out['inflight']} wait={out['wait_sec']}s "
      f"内存可用={out['mem_available_mb']}MB GPU={out['gpu']}"
      f"｜GPU余量={out.get('gpu_free_mb')}MB({out.get('gpu_free_pct')}%)"
      f"｜最长等待={out['wait_sec']}s{'（>10min）' if out.get('wait_over_10m') else ''} "
      f"★ 注：余量与等待**不参与 verdict**（判据缺口，待裁定）"
      + (f"  ⚠ {', '.join(bad)}" if bad else ""))
sys.exit(0 if not bad else 1)
