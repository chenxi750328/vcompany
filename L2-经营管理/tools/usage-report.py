#!/usr/bin/env python3
"""usage-report.py —— DSH/Cursor 用量看板 + 护栏（唯一入口）

展示位置：
  · 网页  http://127.0.0.1:8300/usage.html    （reviews-site 静态站根目录）
  · 数据  reports/usage/latest.json           （供其它系统读取）
  · 告警  超阈值时飞书推送（--notify）

合并说明（2026-11-16 陈小九，总裁「合并成一个」）：
  原来有两套看板：
    A. 本脚本 → reviews-site/usage.html（8300），每小时由 health-watch 调用，
       管「请求次数/异常调用」，但没有 token 量和花费。
    B. tools/token-dashboard.py → reports/token-dashboard.html，
       管「token 量/花费/按会话按模型」，但没定时、要手动跑，内容是估算（步数 × 每步均量）。
  现在合并为本脚本一个：位置和定时沿用 A（8300 + 每小时 + 飞书），
  内容并进 B（token 量、花费、按天/会话/模型），
  并且 token 改成**读实际 usage**，不再靠步数估算。

数据源：
  · ~/.cursor/ai-tracking/ai-code-tracking.db   Cursor 应用自己的本地追踪库
  · ~/.dsh-02/sessions/*/*/session.v4.jsonl.zstd  DSH 会话日志（真实 usage）
  · reports/deepseek-official.json              官方账单（人工导入）
  · ~/.dsh-02/storages/session_projcache/       会话标题

用法：usage-report.py [--notify] [--hours 24] [--days 14] [--rebuild]
"""
from __future__ import annotations
import argparse, collections, csv, datetime, glob, json, os, pathlib, re, sqlite3, subprocess, time

CUR_DB = pathlib.Path("/home/cx/.cursor/ai-tracking/ai-code-tracking.db")
SESS = "/home/cx/.dsh-02/sessions/*/*/session.v4.jsonl.zstd"
PROJ = "/home/cx/.dsh-02/storages/session_projcache/sessions"
OFFICIAL = pathlib.Path("/home/cx/dptest/reports/deepseek-official.json")
# Cursor 官方用量 CSV（网页 Export CSV 下载后落这里，可多份，按天合并去重）
CUR_CSV_DIR = pathlib.Path("/home/cx/dptest/reports/cursor-usage")
# Cursor SDK 自己的 run 记录库：每个 run 一行，usage_json 是**该 run 的累计用量**，
# totalTokens = inputTokens + cacheReadTokens + outputTokens，与 Cursor 官方
# CSV 的 Total Tokens 同口径。这是 DSH 侧唯一能跟官方对得上的取数来源
#（DSH 会话日志只记最后一轮上下文，会小 5~100 倍）。
SDK_STORE = "/home/cx/.cursor/projects/*/sdk-agent-store/*/index.db"
# DSH 自己的会话统计存储：每会话**累计** token 用量（真实值）。
# 2026-11-18 陈小九 修：会话日志 session.v4.jsonl 里今天的 assistant/attempt
# usage 全是 0（31 条全 0、且没有 cacheReadTokens 字段），扫日志只能得到 0；
# 而 DSH 真正的统计在 storages/session_projcache/sessions/*.json 的
# tokenUsage.totals 里（未命中 / 缓存读取 / 输出）。
PROJCACHE = "/home/cx/.dsh-02/storages/session_projcache/sessions/*.json"
SITE = pathlib.Path("/home/cx/dptest/reviews-site")
OUT = pathlib.Path("/home/cx/dptest/reports/usage")
CACHE = OUT / ".token-cache.json"
SNAP = OUT / ".projcache-snapshot.json"
SDK_CACHE = OUT / ".sdk-usage-cache.json"

THRESH = {
    "cursor_hour_records": 800,      # Cursor 本小时改动记录条数
    "cursor_day_records": 8000,      # Cursor 今日改动记录条数
    # 2026-11-16 总裁：日预算按月统计的计费 TOKEN ÷ 30 算，用 token 而不是请求次数。
    # 计费 TOKEN 取 Cursor 用量页的 Total tokens 口径（缓存读取 + 新鲜输入 + 输出），
    # 因为额度就是按这个扣的：11 月周期 2B 见底。
    "monthly_quota_tokens": 2_000_000_000,
    "days_per_month": 30,
    # 请求次数只做展示，不再告警（原 120 次对当前并发偏低，实际 272 次/24h）
    "paid_calls_hour": 0,
    # 缓存命中率低于此值说明同一份上下文在重复按全价计费。
    # 11-08~11-10 实测掉到 10~59%，每步计费 token 从 1.4 万涨到 36 万，额度提前烧光。
    "cache_hit_min": 0.90,
    # DeepSeek 日花费告警（2026-11-19 加）：11-17 ¥21.55、11-18 ¥35.35
    # 都远超平时 ¥2~5，但当时没有任何花费告警，是监控缺口。
    # 阈值 ¥10/天，约等于平时 2~5 倍。
    "ds_daily_cost": 10.0,
    # 近 N 天日均超过这个倍数也告警（防止单日不超标但持续偏高）
    "ds_avg_multiple": 3.0,
}
CACHE_MIN_TOKENS = 200_000   # 命中率样本下限（token），不够不判定
# 调用次数下限：只有 2 次调用时缓存还没热，命中率天然接近 0%，
# 拿它告警就是误报（2026-11-17 实测踩过：24h 窗口只有 2 次调用 → 告警 0.0%）
MIN_HIT_CALLS = 10
FREE_MARK = ("ollama/", "strata")


# ---------------------------------------------------------------- 工具

def ts(v):
    v = float(v)
    return datetime.datetime.fromtimestamp(v / 1000 if v > 1e12 else v)


def is_paid(route: str) -> bool:
    """免费/本地不算钱：ollama 本地、带 free 字样的 openrouter、strata。"""
    r = route.lower()
    if any(r.startswith(x) for x in FREE_MARK):
        return False
    if "free" in r.split("/")[-1]:
        return False
    return True


def prices():
    try:
        d = json.loads(OFFICIAL.read_text(encoding="utf-8"))
        return d.get("prices") or {}, d
    except Exception:
        return {}, {}


def session_titles():
    out = {}
    for p in glob.glob(os.path.join(PROJ, "*.json")):
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        rows = (d.get("record") or {}).get("rows") or {}
        v = lambda k: (rows.get(k) or {}).get("val")
        out[os.path.basename(p)[8:16]] = str(v("title") or "")[:24]
    return out


# ---------------------------------------------------------------- 采集

def cursor_stats():
    out = {"days": {}, "models": {}, "hours": {}, "conversations": {}, "total": 0}
    if not CUR_DB.exists():
        return out
    try:
        con = sqlite3.connect(f"file:{CUR_DB}?mode=ro", uri=True, timeout=15)
        rows = list(con.execute("select model, timestamp, conversationId from ai_code_hashes"))
        con.close()
    except Exception:
        return out
    for model, t, cid in rows:
        try:
            d = ts(t)
        except Exception:
            continue
        if d < datetime.datetime.now() - datetime.timedelta(days=3):
            continue
        day, hour = d.strftime("%m-%d"), d.strftime("%m-%d %H")
        out["days"][day] = out["days"].get(day, 0) + 1
        out["models"][model or "?"] = out["models"].get(model or "?", 0) + 1
        out["hours"][hour] = out["hours"].get(hour, 0) + 1
        out["conversations"][str(cid)] = out["conversations"].get(str(cid), 0) + 1
        out["total"] += 1
    return out


def dsh_stats(hours: int):
    """每个 provider/model 的真实请求数。

    只认 request/header 记录。原实现用宽松正则扫任何含 "provider" 和 "model" 的行，
    把 assistant/message（助手回复正文）也算成调用——24h 报出 4995 次，
    实际只有 623 次，虚高 8 倍。
    """
    cutoff = (datetime.datetime.now() - datetime.timedelta(hours=hours)).timestamp()
    per = collections.Counter()
    for f in glob.glob(SESS):
        try:
            if os.path.getmtime(f) < cutoff - 3600:
                continue
            d = subprocess.run(["zstd", "-dc", f], capture_output=True, timeout=60).stdout.decode("utf-8", "replace")
        except Exception:
            continue
        for line in d.split("\n"):
            if '"request/header"' not in line:
                continue
            t = re.findall(r'"time":(\d{13})', line)
            if not t or max(int(x) for x in t) / 1000 < cutoff:
                continue
            try:
                ev = json.loads(line)
            except Exception:
                continue
            cfg = ((ev.get("data") or {}).get("header") or {}).get("config") or {}
            p, m = cfg.get("provider"), cfg.get("model")
            if p and m:
                per[f"{p}/{m}"] += 1
    return dict(per)


def _scan_session(path: str):
    """扫一个会话文件，返回 {day: {calls, uncached, cached, output, models{}, }}"""
    days = collections.defaultdict(lambda: {"calls": 0, "uncached": 0, "cached": 0,
                                            "output": 0, "models": collections.Counter(),
                                            "prov": collections.Counter()})
    cur = "(未知)"
    try:
        p = subprocess.Popen(["zstd", "-dc", path], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, text=True)
    except Exception:
        return {}
    for line in p.stdout:
        if '"provider"' in line and '"model"' in line and '"request/header"' in line:
            try:
                ev = json.loads(line)
                cfg = ((ev.get("data") or {}).get("header") or {}).get("config") or {}
                if cfg.get("provider") and cfg.get("model"):
                    cur = f"{cfg['provider']}/{cfg['model']}"
            except Exception:
                pass
            continue
        if '"usage"' not in line:
            continue
        try:
            ev = json.loads(line)
        except Exception:
            continue
        ty = ev.get("type")
        t = ev.get("time")
        if not isinstance(t, (int, float)):
            continue
        # 2026-11-19 陈小九：日键统一用 **UTC 日**。
        # 官方 DeepSeek 账单的 day 键（20261118）和 Cursor CSV 的 Date（UTC ISO）
        # 都是 UTC 切日，本地若按 CST 切就会整体错开 8 小时，
        # 表现为「11-17 本地偏少、11-18 本地偏多」，实测按 UTC 对齐后
        # 11-11~11-17 的 输出/缓存 与官方比值收敛到 0.94~1.16x。
        day = datetime.datetime.fromtimestamp(t / 1000, datetime.timezone.utc).strftime("%m-%d")

        # 2026-11-18 陈小九 修：DSH 从 11-17 起把 usage 从
        # assistant/attempt.stream[].chunk.usage 挪到了 assistant/message.message.usage
        # （11-17 起 488/492 条 attempt 的 usage 全是 0 且没有 cacheReadTokens 字段，
        #   而 message.usage 有 7808 条带真数据和 cacheReadTokens）。
        # 两个位置都收，老会话和新会话都不漏。
        if ty == "assistant/message":
            _d = ev.get("data") or {}
            u = _d.get("usage") or ((_d.get("message") or {}).get("usage")) or {}
            i = u.get("inputTokens") or 0
            c = u.get("cacheReadTokens") or 0
            o = u.get("outputTokens") or 0
            if i or c or o:
                D = days[day]
                D["calls"] += 1
                D["uncached"] += i
                D["cached"] += c
                D["output"] += o
                D["models"][cur] += i + c + o
                D["prov"][cur.split("/")[0]] += i + c + o
                hh = datetime.datetime.fromtimestamp(t / 1000, datetime.timezone.utc).strftime("%m-%d %H")
                hv = D.setdefault("hours", {}).setdefault(hh, [0, 0, 0])
                hv[0] += i
                hv[1] += c
                hv[2] += 1
            continue
        if ty != "assistant/attempt":
            continue
        for blk in (ev.get("data") or {}).get("stream") or []:
            ch = blk.get("chunk") or {}
            if ch.get("type") != "usage":
                continue
            u = ch.get("usage") or {}
            i = u.get("inputTokens") or 0
            c = u.get("cacheReadTokens") or 0
            o = u.get("outputTokens") or 0
            if i == 0 and c == 0 and o == 0:
                continue
            D = days[day]
            D["calls"] += 1
            D["uncached"] += i
            D["cached"] += c
            D["output"] += o
            D["models"][cur] += i + c + o
            D["prov"][cur.split("/")[0]] += i + c + o
            hh = datetime.datetime.fromtimestamp(t / 1000, datetime.timezone.utc).strftime("%m-%d %H")
            H = D.setdefault("hours", {})
            hv = H.setdefault(hh, [0, 0, 0])
            hv[0] += i
            hv[1] += c
            hv[2] += 1
    p.stdout.close()
    try:
        p.wait(timeout=10)
    except Exception:
        p.kill()
    return {k: {**v, "models": dict(v["models"]), "prov": dict(v["prov"]),
                "hours": v.get("hours", {})} for k, v in days.items()}


def token_stats(rebuild: bool = False):
    """真实 token 用量，按天/会话/模型聚合。带 mtime+size 增量缓存。"""
    cache = {}
    if CACHE.exists() and not rebuild:
        try:
            cache = json.loads(CACHE.read_text(encoding="utf-8"))
        except Exception:
            cache = {}
    fresh, rescanned = {}, 0
    for f in glob.glob(SESS):
        try:
            mt, sz = os.path.getmtime(f), os.path.getsize(f)
        except OSError:
            continue
        sid = os.path.basename(os.path.dirname(f))[8:16]
        ent = cache.get(f)
        if ent and ent.get("mtime") == mt and ent.get("size") == sz and "days" in ent:
            fresh[sid] = ent["days"]
        else:
            fresh[sid] = _scan_session(f)
            cache[f] = {"mtime": mt, "size": sz, "days": fresh[sid]}
            rescanned += 1
    OUT.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(cache), encoding="utf-8")

    # 聚合
    day = collections.defaultdict(lambda: {"calls": 0, "uncached": 0, "cached": 0, "output": 0,
                                           "models": collections.Counter(),
                                           "prov": collections.Counter()})
    hours = collections.defaultdict(lambda: [0, 0, 0])
    sess = collections.defaultdict(lambda: {"calls": 0, "uncached": 0, "cached": 0, "output": 0,
                                            "days": set(), "models": collections.Counter()})
    for sid, daymap in fresh.items():
        for d, b in daymap.items():
            D = day[d]
            for k in ("calls", "uncached", "cached", "output"):
                D[k] += b[k]
            for m, n in b["models"].items():
                D["models"][m] += n
            for pv, n in (b.get("prov") or {}).items():
                D["prov"][pv] += n
            for hh, hv in (b.get("hours") or {}).items():
                hours[hh][0] += hv[0]
                hours[hh][1] += hv[1]
                hours[hh][2] += (hv[2] if len(hv) > 2 else 0)
            S = sess[sid]
            for k in ("calls", "uncached", "cached", "output"):
                S[k] += b[k]
            S["days"].add(d)
            for m, n in b["models"].items():
                S["models"][m] += n
    out = {"days": {}, "sessions": {},
           "hours": {k: {"uncached": v[0], "cached": v[1], "calls": v[2]}
                     for k, v in sorted(hours.items())},
           "rescanned": rescanned, "files": len(fresh)}
    for d, D in day.items():
        out["days"][d] = {**{k: D[k] for k in ("calls", "uncached", "cached", "output")},
                          "models": dict(D["models"]), "prov": dict(D["prov"])}
    for sid, S in sess.items():
        if S["calls"] == 0:
            continue
        out["sessions"][sid] = {**{k: S[k] for k in ("calls", "uncached", "cached", "output")},
                                "days": sorted(S["days"]), "models": dict(S["models"])}
    return out


def deepseek_usage():
    """DeepSeek 侧的本地用量，按 **UTC 日**聚合。

    2026-11-19 陈小九：这是唯一和官方 DeepSeek 账单对得上的口径，实测
    11-11~11-17 的输出/缓存 与官方比值收敛在 0.94~1.16x。
    口径要点（三条缺一不可）：
      ① 数据位置：assistant/message 的 data.usage（不是 assistant/attempt）
      ② 日界：UTC 日（官方账单 day 键和 Cursor CSV 都是 UTC）
      ③ 只要 deepseek 的 provider（deepseek-official / deepseek-account）
    单独实现而不是复用 token_stats，是为了让这段逻辑保持简单、可核对。
    """
    per = collections.defaultdict(lambda: {"input": 0, "cache": 0, "output": 0, "calls": 0})
    now_ts = time.time()
    # 两个 DSH 安装都要扫：WSL(DSH0.2) + Windows(DSH)
    _all = []
    for _r in (SESS, "/mnt/c/Users/chenx/.dsh/sessions/*/*/session.v4.jsonl.zstd"):
        _all += glob.glob(_r)
    for f in _all:
        try:
            if os.path.getmtime(f) < now_ts - 12 * 86400:
                continue
        except OSError:
            continue
        try:
            p = subprocess.Popen(["zstd", "-dc", f], stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, text=True)
        except Exception:
            continue
        cur = ""
        for line in p.stdout:
            if '"request/header"' in line:
                try:
                    ev = json.loads(line)
                    cfg = ((ev.get("data") or {}).get("header") or {}).get("config") or {}
                    if cfg.get("model"):
                        cur = "%s/%s" % (cfg.get("provider"), cfg.get("model"))
                except Exception:
                    pass
                continue
            if '"assistant/message"' not in line or '"usage"' not in line:
                continue
            if "deepseek" not in cur:
                continue
            try:
                ev = json.loads(line)
            except Exception:
                continue
            t = ev.get("time")
            if not isinstance(t, (int, float)):
                continue
            u = (ev.get("data") or {}).get("usage")
            if not isinstance(u, dict):
                continue
            i = u.get("inputTokens") or 0
            c = u.get("cacheReadTokens") or 0
            o = u.get("outputTokens") or 0
            if not (i or c or o):
                continue
            day = datetime.datetime.fromtimestamp(t / 1000, datetime.timezone.utc).strftime("%m-%d")
            D = per[day]
            D["input"] += i
            D["cache"] += c
            D["output"] += o
            D["calls"] += 1
        p.stdout.close()
        try:
            p.wait(timeout=10)
        except Exception:
            p.kill()
    out = {}
    for d, D in per.items():
        tot = D["input"] + D["cache"] + D["output"]
        out[d] = {**D, "total": tot,
                  "hit": (D["cache"] / (D["cache"] + D["input"])) if (D["cache"] + D["input"]) else 0.0}
    return out


def local_stats(snapshot_write: bool = True):
    """DSH 本地统计：读 session_projcache 的 tokenUsage.totals（每会话累计）。

    顺带存一份按日快照，用来算「今天用了多少」= 今日累计 - 昨日快照。
    """
    sess = []
    tot = {"uncached": 0, "cached": 0, "output": 0}
    for f in glob.glob(PROJCACHE):
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        rows = (d.get("record") or {}).get("rows") or {}
        v = lambda k: (rows.get(k) or {}).get("val")
        tu = (v("tokenUsage") or {}).get("totals") or {}
        st = v("sessionStats") or {}
        unc = tu.get("uncachedInputTokens") or 0
        cr = tu.get("cacheReadTokens") or 0
        ou = tu.get("outputTokens") or 0
        if unc == 0 and cr == 0 and ou == 0:
            continue
        sid = os.path.basename(f)[8:16]
        sess.append({"sid": sid, "title": str(v("title") or "")[:24],
                     "uncached": unc, "cached": cr, "output": ou,
                     "steps": st.get("steps") or 0, "turns": st.get("turns") or 0})
        tot["uncached"] += unc
        tot["cached"] += cr
        tot["output"] += ou
    sess.sort(key=lambda x: -(x["cached"] + x["uncached"]))
    today = datetime.datetime.now().strftime("%Y-%m-%d")

    # 快照：按 session 存，便于算增量
    snap = {}
    if SNAP.exists():
        try:
            snap = json.loads(SNAP.read_text(encoding="utf-8"))
        except Exception:
            snap = {}
    prev_days = sorted(k for k in snap.keys() if k != today)
    prev = snap.get(prev_days[-1]) if prev_days else None
    delta = None
    if prev:
        cur = {x["sid"]: x for x in sess}
        du = dc = do = 0
        for sid, x in cur.items():
            p = prev.get(sid) or {}
            du += max(0, x["uncached"] - (p.get("uncached") or 0))
            dc += max(0, x["cached"] - (p.get("cached") or 0))
            do += max(0, x["output"] - (p.get("output") or 0))
        delta = {"since": prev_days[-1], "uncached": du, "cached": dc, "output": do,
                 "total": du + dc + do}
    if snapshot_write:
        snap[today] = {x["sid"]: {"uncached": x["uncached"], "cached": x["cached"],
                                  "output": x["output"]} for x in sess}
        # 只留最近 30 天
        for k in sorted(snap.keys())[:-30]:
            snap.pop(k, None)
        try:
            OUT.mkdir(parents=True, exist_ok=True)
            SNAP.write_text(json.dumps(snap), encoding="utf-8")
        except Exception:
            pass
    total = tot["uncached"] + tot["cached"] + tot["output"]
    return {"sessions": sess[:20], "totals": {**tot, "total": total},
            "hit": (tot["cached"] / (tot["cached"] + tot["uncached"]))
                   if (tot["cached"] + tot["uncached"]) else 0.0,
            "delta": delta, "snapshot_days": len(snap), "now": today}


def ds_official():
    """DeepSeek 官方账单（按天，跨 key 求和）。

    2026-11-18 陈小九 加：看板原来的花费是「token × 单价」估出来的，而 token 又取自
    DSH 会话日志（只覆盖 DSH 自己发出去的请求）。实测 2026-11-18 官方 ¥35.35、
    7.38 亿 token，看板却显示 0.3M / 几毛钱，差 2400 倍。
    官方账单才是唯一准的花费来源，必须直接用。
    """
    days = collections.defaultdict(lambda: {"hit": 0, "miss": 0, "out": 0,
                                            "cost": 0.0, "keys": collections.Counter()})
    try:
        d = json.loads(OFFICIAL.read_text(encoding="utf-8"))
    except Exception:
        return {"days": {}, "generated": None, "fetched": None, "keys": []}
    for name, k in (d.get("keys") or {}).items():
        for day, v in (k.get("days") or {}).items():
            # 账单日键是 20261118 这种格式 → 转成本地 11-18
            if len(day) == 8:
                key = f"{day[4:6]}-{day[6:8]}"
            else:
                key = day
            D = days[key]
            D["hit"] += v.get("hit") or 0
            D["miss"] += v.get("miss") or 0
            D["out"] += v.get("out") or 0
            D["cost"] += v.get("cost") or 0.0
            D["keys"][name] += v.get("cost") or 0.0
    return {"days": {k: {**v, "keys": dict(v["keys"]), "total": v["hit"] + v["miss"] + v["out"]}
                     for k, v in days.items()},
            "generated": d.get("generated_at"), "fetched": d.get("fetched"),
            "keys": list((d.get("keys") or {}).keys())}


def sdk_usage(rebuild: bool = False):
    """按天聚合 Cursor SDK 的 run 累计用量。带 mtime+size 增量缓存。

    返回 {"days": {day: {total, runs, models{}}}, "dbs": 库数, "runs": run 数}
    day 按本地时区切（created_at 是 UTC ISO）。
    """
    cache = {}
    if SDK_CACHE.exists() and not rebuild:
        try:
            cache = json.loads(SDK_CACHE.read_text(encoding="utf-8"))
        except Exception:
            cache = {}
    days = collections.defaultdict(lambda: {"total": 0, "runs": 0,
                                            "models": collections.Counter()})
    dbs = glob.glob(SDK_STORE)
    rescanned = 0
    runs_n = 0
    for p in dbs:
        try:
            mt, sz = os.path.getmtime(p), os.path.getsize(p)
        except OSError:
            continue
        ent = cache.get(p)
        if not (ent and ent.get("mtime") == mt and ent.get("size") == sz and "days" in ent):
            ent = {"mtime": mt, "size": sz, "days": {}}
            try:
                con = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=5)
                rows = con.execute(
                    "select model, usage_json, created_at from runs "
                    "where usage_json is not null and usage_json != 'None'").fetchall()
                con.close()
            except Exception:
                rows = []
            acc = collections.defaultdict(lambda: {"total": 0, "runs": 0,
                                                   "models": collections.Counter()})
            for model, uj, created in rows:
                try:
                    u = json.loads(uj)
                except Exception:
                    continue
                tot = u.get("totalTokens") or ((u.get("inputTokens") or 0)
                                               + (u.get("cacheReadTokens") or 0)
                                               + (u.get("outputTokens") or 0))
                if not tot:
                    continue
                try:
                    dt = datetime.datetime.strptime(str(created)[:19], "%Y-%m-%dT%H:%M:%S").replace(
                        tzinfo=datetime.timezone.utc)
                except Exception:
                    continue
                day = dt.astimezone().strftime("%m-%d")
                a = acc[day]
                a["total"] += tot
                a["runs"] += 1
                if model:
                    a["models"][str(model)] += tot
            ent["days"] = {k: {**v, "models": dict(v["models"])} for k, v in acc.items()}
            cache[p] = ent
            rescanned += 1
        for day, v in ent["days"].items():
            D = days[day]
            D["total"] += v["total"]
            D["runs"] += v["runs"]
            for m, n in v["models"].items():
                D["models"][m] += n
            runs_n += v["runs"]
    OUT.mkdir(parents=True, exist_ok=True)
    try:
        SDK_CACHE.write_text(json.dumps(cache), encoding="utf-8")
    except Exception:
        pass
    return {"days": {k: {**v, "models": dict(v["models"])} for k, v in days.items()},
            "dbs": len(dbs), "runs": runs_n, "rescanned": rescanned}


def official_stats():
    """读 Cursor 官方用量 CSV，按天聚合。

    CSV 列：Date, Cloud Agent ID, Automation ID, Kind, Model, Max Mode,
            Input (w/ Cache Write), Input (w/o Cache Write), Cache Read,
            Output Tokens, Total Tokens, Cost
    同一事件可能出现在多份导出里（导出区间重叠），按
    (Date, Model, Total Tokens) 去重，避免重复累加。
    """
    import glob
    days = collections.defaultdict(lambda: {"total": 0, "cached": 0, "fresh": 0,
                                            "output": 0, "events": 0,
                                            "models": collections.Counter()})
    seen = set()
    files = []
    newest = 0.0
    for f in sorted(glob.glob(str(CUR_CSV_DIR / "*.csv"))):
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                rd = csv.DictReader(fh)
                for r in rd:
                    key = (r.get("Date", ""), r.get("Model", ""), r.get("Total Tokens", ""),
                           r.get("Cache Read", ""), r.get("Output Tokens", ""))
                    if key in seen:
                        continue
                    seen.add(key)
                    raw = (r.get("Date") or "")
                    # 2026-11-16 陈小九 修：CSV 的 Date 是 UTC ISO
                    # （形如 2026-11-16T05:17:29.922Z），DSH 侧按本地日切。
                    # 直接比会错 8 小时，出现 0.34x 这种「DSH 比官方还多」的假象。
                    # 用 UTC 日（CSV 的 Date 本身是 UTC），和本地统计同口径
                    day = raw[5:10] if len(raw) >= 10 else None
                    if not day:
                        continue
                    tot = int(r.get("Total Tokens") or 0)
                    cr = int(r.get("Cache Read") or 0)
                    cw = int(r.get("Input (w/ Cache Write)") or 0)
                    inn = int(r.get("Input (w/o Cache Write)") or 0)
                    ou = int(r.get("Output Tokens") or 0)
                    D = days[day]
                    D["total"] += tot
                    D["cached"] += cr
                    D["fresh"] += cw + inn
                    D["output"] += ou
                    D["events"] += 1
                    if r.get("Model"):
                        D["models"][r["Model"]] += tot
            files.append(os.path.basename(f))
            newest = max(newest, os.path.getmtime(f))
        except Exception:
            continue
    return {"days": {k: {**v, "models": dict(v["models"])} for k, v in days.items()},
            "files": files,
            "latest": datetime.datetime.fromtimestamp(newest).isoformat(timespec="seconds") if newest else None,
            "newest_mtime": newest}


def cache_stats(hours: int, tokens):
    """缓存命中率：从 token_stats 已聚合的按小时数据里取，不再二次扫盘。"""
    cutoff = datetime.datetime.now() - datetime.timedelta(hours=hours)
    unc = cr = 0
    calls = 0
    hourly = {}
    for k, v in (tokens.get("hours") or {}).items():
        try:
            hdt = datetime.datetime.strptime(k, "%m-%d %H").replace(year=cutoff.year)
        except Exception:
            continue
        if hdt < cutoff:
            continue
        unc += v["uncached"]
        cr += v["cached"]
        calls += (v.get("calls") or 0)
        tot = v["uncached"] + v["cached"]
        hourly[k] = {"uncached": v["uncached"], "cached": v["cached"],
                     "calls": v.get("calls") or 0,
                     "hit": (v["cached"] / tot) if tot else 0.0}
    tot = unc + cr
    return {"hours": hours, "calls": calls, "uncached": unc, "cached": cr, "input": tot,
            "hit": (cr / tot) if tot else 0.0,
            "sufficient": (tot >= CACHE_MIN_TOKENS and calls >= MIN_HIT_CALLS),
            "hourly": hourly}


# ---------------------------------------------------------------- 主流程

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--notify", action="store_true")
    ap.add_argument("--hours", type=int, default=24)
    ap.add_argument("--days", type=int, default=14, help="看板展示最近几天")
    ap.add_argument("--rebuild", action="store_true", help="忽略增量缓存，全量重扫")
    a = ap.parse_args()

    now = datetime.datetime.now()
    cs = cursor_stats()
    ds = dsh_stats(a.hours)
    toks = token_stats(a.rebuild)
    ca = cache_stats(a.hours, toks)
    offu = official_stats()
    sdk = sdk_usage(a.rebuild)
    dso = ds_official()
    loc = local_stats()
    ds_local = deepseek_usage()
    pr, off = prices()
    titles = session_titles()

    this_hour = now.strftime("%m-%d %H")
    today = now.strftime("%m-%d")
    cur_hour = cs["hours"].get(this_hour, 0)
    cur_day = cs["days"].get(today, 0)
    total_calls = sum(ds.values())
    paid = sum(n for k, n in ds.items() if is_paid(k))

    # 日预算（总裁口径：月度计费 TOKEN ÷ 30）
    daily_budget = THRESH["monthly_quota_tokens"] // max(1, THRESH["days_per_month"])
    today_tok = toks["days"].get(today) or {}
    today_total = (today_tok.get("cached", 0) + today_tok.get("uncached", 0)
                   + (today_tok.get("output") or 0))
    # 近 24h：用按小时聚合累加
    cut24 = (now - datetime.timedelta(hours=24)).strftime("%m-%d %H")
    h24 = toks.get("hours") or {}
    tok24_cached = tok24_unc = 0
    for k, v in h24.items():
        if k >= cut24:
            tok24_cached += v["cached"]
            tok24_unc += v["uncached"]
    tok24 = tok24_cached + tok24_unc

    # ---- 花费（按 deepseek-flash 单价折算，和旧看板口径一致）----
    pf = pr.get("deepseek-flash") or {"hit": 2e-8, "miss": 1e-6, "out": 4e-6}
    days_sorted = sorted(toks["days"])[-a.days:]
    day_rows = []
    tot_cached = tot_unc = tot_out = 0
    for d in days_sorted:
        D = toks["days"][d]
        cost = D["cached"] * pf["hit"] + D["uncached"] * pf["miss"] + D["output"] * pf["out"]
        day_rows.append((d, D, cost))
        tot_cached += D["cached"]; tot_unc += D["uncached"]; tot_out += D["output"]
    tot_cost = tot_cached * pf["hit"] + tot_unc * pf["miss"] + tot_out * pf["out"]
    tot_hit = (tot_cached / (tot_cached + tot_unc)) if (tot_cached + tot_unc) else 0.0

    # ---- DeepSeek 官方账单（唯一准的花费来源）----
    ds_days = dso.get("days") or {}
    today_key = now.strftime("%m-%d")
    ds_today = ds_days.get(today_key) or {}
    ds_recent = [d for d in sorted(ds_days) if d in set(sorted(ds_days)[-a.days:])]
    ds_sum_cost = sum((ds_days[d].get("cost") or 0) for d in ds_recent)
    ds_sum_tok = sum((ds_days[d].get("total") or 0) for d in ds_recent)
    ds_today_cost = ds_today.get("cost") or 0.0
    ds_today_tok = ds_today.get("total") or 0
    ds_today_hit = ds_today.get("hit") or 0
    # 2026-11-20 总裁令：把「钱怎么分到 hit/miss/out 三档」直接画出来。
    # 单价不写死：先用仓库价目表 P；再由当天账单反推平均单价，做两列对比，
    # 避免再出现"按表算 ¥28.99、账单 ¥44.42"这种表算不出账的情况（见 tools/price-reconcile.py）。
    ds_today_miss = ds_today.get("miss") or 0
    ds_today_out = ds_today.get("out") or 0
    _P = prices()[0] if isinstance(prices(), tuple) else (prices() or {})
    _p_hit, _p_miss, _p_out = (_P.get("hit", 2e-8), _P.get("miss", 1e-6), _P.get("out", 4e-6))
    _cost_tbl = ds_today_hit * _p_hit + ds_today_miss * _p_miss + ds_today_out * _p_out
    # 账单-反推三档：按命中价 = (账单 - miss - out) / hit
    _rest = ds_today_cost - ds_today_miss * _p_miss - ds_today_out * _p_out
    _p_hit_real = (_rest / ds_today_hit) if ds_today_hit else 0
    _c_hit = ds_today_hit * _p_hit_real
    _c_miss = ds_today_miss * _p_miss
    _c_out = ds_today_out * _p_out
    off_today = ((offu.get("days") or {}).get(today_key) or {}).get("total", 0)

    # ---- 告警 ----
    alerts = []
    if cur_hour > THRESH["cursor_hour_records"]:
        alerts.append(f"Cursor 本小时 {cur_hour} 条 > {THRESH['cursor_hour_records']}")
    if cur_day > THRESH["cursor_day_records"]:
        alerts.append(f"Cursor 今日 {cur_day} 条 > {THRESH['cursor_day_records']}")
    if off_today > daily_budget:
        alerts.append(f"Cursor 今日 {off_today/1e6:.1f}M token > 日预算 {daily_budget/1e6:.1f}M"
                      f"（月度额度 {THRESH['monthly_quota_tokens']/1e9:.1f}B ÷ {THRESH['days_per_month']}）")
    # DeepSeek 花费告警
    if ds_today_cost > THRESH["ds_daily_cost"]:
        alerts.append(f"DeepSeek 今日花费 ¥{ds_today_cost:.2f} > ¥{THRESH['ds_daily_cost']:.0f}"
                      f"（{ds_today_tok/1e6:.0f}M token，命中率 "
                      f"{100*ds_today_hit/max(1,ds_today_tok):.1f}%）")
    if len(ds_recent) >= 3:
        _avg = ds_sum_cost / len(ds_recent)
        _base = sorted((ds_days[d].get("cost") or 0) for d in ds_recent)[len(ds_recent) // 2]
        if _base > 0 and _avg > _base * THRESH["ds_avg_multiple"]:
            alerts.append(f"DeepSeek 近 {len(ds_recent)} 天日均 ¥{_avg:.2f}"
                          f" > 中位数 ¥{_base:.2f} 的 {THRESH['ds_avg_multiple']:.0f} 倍")
    if ca["sufficient"] and ca["hit"] < THRESH["cache_hit_min"]:
        alerts.append(f"缓存命中率 {ca['hit']*100:.1f}% < {THRESH['cache_hit_min']*100:.0f}%"
                      f"（近 {a.hours}h，新鲜 {ca['uncached']:,} / 缓存 {ca['cached']:,}）")

    data = {"generated": now.isoformat(timespec="seconds"),
            "cursor": cs, "dsh": ds, "cache": ca,
            "tokens": {"days": toks["days"], "sessions": toks["sessions"],
                       "hours": toks["hours"],
                       "files": toks["files"], "rescanned": toks["rescanned"],
                       "totals": {"cached": tot_cached, "uncached": tot_unc,
                                  "output": tot_out, "cost": tot_cost, "hit": tot_hit}},
            "official_usage": offu, "sdk_usage": sdk, "deepseek_official": dso,
            "local": loc, "deepseek_local": ds_local,
            "alerts": alerts, "thresholds": THRESH,
            "prices": pf, "this_hour": cur_hour, "today": cur_day,
            "paid_calls": paid, "total_calls": total_calls,
            "budget": {"daily": daily_budget, "today": off_today, "last24h": tok24,
                       "dsh_today": today_total,
                       "monthly": THRESH["monthly_quota_tokens"],
                       "days": THRESH["days_per_month"],
                       "over": today_total > daily_budget}}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "latest.json").write_text(json.dumps(data, ensure_ascii=False, indent=2))
    (OUT / f"usage-{today}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2))

    # ---- HTML ----
    def tbl(header, rows_html):
        h = "".join(f"<th>{c}</th>" for c in header)
        return f"<table><tr>{h}</tr>{rows_html}</table>"

    def rank(d, n=10):
        return "".join(f"<tr><td>{k}</td><td class='n'>{v:,}</td></tr>"
                       for k, v in sorted(d.items(), key=lambda x: -x[1])[:n])

    day_tr = "".join(
        f"<tr><td>{d}</td><td class='n'>{D['calls']}</td>"
        f"<td class='n'>{D['uncached']:,}</td><td class='n'>{D['cached']:,}</td>"
        f"<td class='n' style='color:{'#c00' if (D['cached']+D['uncached']) and D['cached']/(D['cached']+D['uncached']) < THRESH['cache_hit_min'] else '#080'}'>"
        f"{100*D['cached']/max(1,D['cached']+D['uncached']):.1f}%</td>"
        f"<td class='n'>{D['output']:,}</td><td class='n'>¥{(ds_days.get(d) or {}).get('cost', 0):.2f}</td>"
        f"<td class='n' style='color:{'#c00' if (D['cached']+D['uncached']+D['output']) > daily_budget else '#080'}'>"
        f"{100*(D['cached']+D['uncached']+D['output'])/max(1,daily_budget):.0f}%</td></tr>"
        for d, D, cost in day_rows)

    # 2026-11-16：这张表的口径是「会话日志里网关上报的单轮上下文」，
    # 与上方官方/DSH-SDK 的累计口径不同，只用来回答「哪个会话在活跃」。
    # 过滤掉调得太少（缓存还没热，命中率天然低，看它没意义）和太久没动的。
    recent_days = set(sorted(toks["days"].keys())[-7:])
    sess_filtered = {
        sid: S for sid, S in toks["sessions"].items()
        if S.get("calls", 0) >= 3 and (set(S.get("days") or []) & recent_days)
    }
    sess_sorted = sorted(sess_filtered.items(),
                         key=lambda kv: -(kv[1]["cached"] + kv[1]["uncached"]))[:15]
    sess_tr = "".join(
        f"<tr><td>{sid}</td><td>{titles.get(sid,'')}</td><td class='n'>{S['calls']}</td>"
        f"<td class='n'>{S['uncached']:,}</td><td class='n'>{S['cached']:,}</td>"
        f"<td class='n' style='color:{'#c00' if (S['cached']+S['uncached']) and S['cached']/(S['cached']+S['uncached']) < THRESH['cache_hit_min'] else '#080'}'>"
        f"{100*S['cached']/max(1,S['cached']+S['uncached']):.1f}%</td>"
        f"<td class='n'>{S['output']:,}</td></tr>"
        for sid, S in sess_sorted)

    model_agg = collections.Counter()
    for D in toks["days"].values():
        for m, n in D["models"].items():
            model_agg[m] += n

    hour_tr = "".join(
        f"<tr><td>{k}</td><td class='n'>{v['uncached']:,}</td><td class='n'>{v['cached']:,}</td>"
        f"<td class='n' style='color:{'#c00' if (v['uncached']+v['cached'])>=50000 and v['hit']<THRESH['cache_hit_min'] else '#222'}'>"
        f"{v['hit']*100:.1f}%</td></tr>"
        for k, v in ca["hourly"].items())

    # ---- 官方 vs DSH 对比 ----
    off_days = offu.get("days") or {}
    sdk_days = sdk.get("days") or {}
    cmp_days = sorted(set(list(off_days.keys()) + list(sdk_days.keys())))[-a.days:]
    cmp_tr = ""
    off_sum = sdk_sum = 0
    for d in cmp_days:
        o = off_days.get(d) or {}
        s2 = sdk_days.get(d) or {}
        otot = o.get("total", 0)
        stot = s2.get("total", 0)
        off_sum += otot
        sdk_sum += stot
        cov = (100.0 * stot / otot) if otot else None
        gap = otot - stot
        over = otot > daily_budget
        cov_col = '#888' if cov is None else ('#c00' if cov < 70 else ('#c80' if cov < 90 else '#080'))
        cmp_tr += (
            f"<tr><td>{d}</td>"
            f"<td class='n'>{otot/1e6:.1f}M</td>"
            f"<td class='n' style='color:{'#c00' if over else '#222'}'>{100*otot/max(1,daily_budget):.0f}%</td>"
            f"<td class='n'>{stot/1e6:.1f}M</td>"
            f"<td class='n' style='color:{cov_col}'>{('%.0f%%' % cov) if cov is not None else '-'}</td>"
            f"<td class='n'>{gap/1e6:+.1f}M</td>"
            f"<td class='n'>{s2.get('runs',0)}</td>"
            f"<td class='n'>{o.get('cached',0)/1e6:.1f}M</td>"
            f"<td class='n'>{o.get('fresh',0)/1e6:.2f}M</td></tr>")
    official_block = ""
    tot_cov = (100.0 * sdk_sum / off_sum) if off_sum else None
    if off_days or sdk_days:
        official_block = (
            "<h2>官方 vs DSH-SDK（同一天，UTC 日）</h2>"
            + tbl(["日期", "官方 Total", "占日预算", "DSH-SDK", "覆盖率", "差额", "run 数",
                   "官方缓存读取", "官方新鲜输入"], cmp_tr)
            + f"<div class='meta'>官方合计 {off_sum/1e6:.1f}M ｜ DSH-SDK 合计 {sdk_sum/1e6:.1f}M ｜ "
              f"覆盖率 {('%.0f%%' % tot_cov) if tot_cov is not None else '-'} ｜ "
              f"差额（=Cursor App 等其他客户端）{(off_sum-sdk_sum)/1e6:.1f}M ｜ "
              f"SDK 库 {sdk.get('dbs',0)} 个 / {sdk.get('runs',0)} 个 run ｜ "
              f"CSV {len(offu.get('files') or [])} 份 ｜ 最新 {offu.get('latest') or '-'}</div>")
    else:
        official_block = ("<h2>官方 vs DSH</h2><div class='warn'>尚未导入 Cursor 官方 CSV。"
                          "导出后放到 <code>reports/cursor-usage/</code> 即自动读取。</div>")

    # ---- DeepSeek 对账（本地 vs 官方账单，UTC 日）----
    ds_local_days = ds_local or {}
    ds_cmp_days = sorted(set(list(ds_local_days.keys()) + list((dso.get("days") or {}).keys())))[-a.days:]
    ds_tr = ""
    ds_off_sum = ds_loc_sum = 0
    for d in ds_cmp_days:
        L = ds_local_days.get(d) or {}
        B = (dso.get("days") or {}).get(d) or {}
        lt = L.get("total", 0)
        bt = B.get("total", 0)
        ds_off_sum += bt
        ds_loc_sum += lt
        ratio = (lt / bt) if bt else None
        rc = '#888' if ratio is None else ('#c00' if not (0.95 <= ratio <= 1.05) else '#080')
        ds_tr += (
            f"<tr><td>{d}</td>"
            f"<td class='n'>{lt/1e6:.1f}M</td>"
            f"<td class='n'>{bt/1e6:.1f}M</td>"
            f"<td class='n' style='color:{rc}'>{('%.3fx' % ratio) if ratio else '-'}</td>"
            f"<td class='n'>{B.get('cost',0):.2f}</td>"
            f"<td class='n'>{L.get('hit',0)*100:.1f}%</td></tr>")
    ds_ratio_all = (ds_loc_sum / ds_off_sum) if ds_off_sum else None
    ds_block = ("<h2>DeepSeek 对账（本地 vs 官方账单，UTC 日）</h2>"
                + (tbl(["日期", "本地", "官方账单", "本地/官方", "官方花费", "本地命中率"], ds_tr)
                   if ds_tr else "")
                + f"<div class='meta'>本地合计 {ds_loc_sum/1e6:.1f}M ｜ 官方合计 {ds_off_sum/1e6:.1f}M ｜ "
                  f"总体比值 {('%.3fx' % ds_ratio_all) if ds_ratio_all else '-'} ｜ "
                  f"口径：assistant/message.data.usage，UTC 日，只取 deepseek provider，扫两个 DSH 根</div>")

    html = f"""<!doctype html><html lang="zh"><meta charset="utf-8">
<title>DSH 用量看板</title><style>
body{{font:14px/1.6 system-ui,-apple-system,"Noto Sans CJK SC",sans-serif;margin:24px;color:#222;max-width:1100px}}
h1{{font-size:20px;margin:0 0 4px}} h2{{font-size:15px;margin:24px 0 6px;color:#444}}
.meta{{color:#666;font-size:12px}} .n{{text-align:right;font-variant-numeric:tabular-nums}}
table{{border-collapse:collapse;width:100%;margin-bottom:8px}}
td,th{{border-bottom:1px solid #eee;padding:4px 8px;text-align:left}}
th{{color:#666;font-weight:500;font-size:12px}}
.warn{{background:#fff4f4;border-left:4px solid #e33;padding:8px 12px;margin:12px 0}}
.ok{{background:#f4fff6;border-left:4px solid #2a2;padding:8px 12px;margin:12px 0}}
.card{{display:inline-block;border:1px solid #eee;border-radius:8px;padding:10px 16px;margin:6px 10px 6px 0;min-width:150px}}
.big{{font-size:22px;font-weight:600}}
</style>
<h1>DSH 用量看板</h1>
<div class="meta">生成于 {now:%Y-%m-%d %H:%M:%S} ｜ 数据源：Cursor 本地追踪库 + DSH 会话实际 usage + 官方账单 ｜ 请求统计近 {a.hours}h，token 明细近 {a.days} 天</div>
{'<div class="warn">⚠️ ' + '<br>'.join(alerts) + '</div>' if alerts else '<div class="ok">✅ 全部指标在阈值内</div>'}
<div>
<div class="card"><div class="meta">缓存命中率（{a.hours}h）</div><div class="big" style="color:{'#c00' if (ca['sufficient'] and ca['hit']<THRESH['cache_hit_min']) else ('#888' if not ca['sufficient'] else '#080')}">{('样本不足' if not ca['sufficient'] else f"{ca['hit']*100:.1f}%")}</div><div class="meta">新鲜 {ca['uncached']:,} / 缓存 {ca['cached']:,} ｜ 调用 {ca.get('calls',0)}</div></div>
<div class="card" style="border-color:#c80"><div class="meta">DeepSeek 官方花费（今日）</div><div class="big">¥{ds_today_cost:.2f}</div><div class="meta">今日 {ds_today_tok/1e6:.0f}M token（缓存命中 {100*ds_today_hit/max(1,ds_today_tok):.1f}%）｜ 近 {a.days} 天 ¥{ds_sum_cost:.2f}</div></div>
<div class="card"><div class="meta">钱花在哪（今日 ¥{ds_today_cost:.2f} 的三档拆分 · 按账单反推）</div>
<table style="width:100%;font-size:12px;border-collapse:collapse">
<tr><th align=left>档位</th><th align=right>token</th><th align=right>占量</th><th align=right>单价</th><th align=right>金额</th><th align=right>占钱</th></tr>
<tr><td>命中 hit</td><td align=right>{ds_today_hit/1e6:.1f}M</td><td align=right>{100*ds_today_hit/max(1,ds_today_tok):.1f}%</td><td align=right>¥{_p_hit_real*1e6:.4f}/M</td><td align=right>¥{_c_hit:.2f}</td><td align=right>{100*_c_hit/max(ds_today_cost,1e-9):.0f}%</td></tr>
<tr><td>未命中 miss</td><td align=right>{ds_today_miss/1e6:.7f}M</td><td align=right>{100*ds_today_miss/max(1,ds_today_tok):.1f}%</td><td align=right>¥{_p_miss*1e6:.2f}/M</td><td align=right>¥{_c_miss:.2f}</td><td align=right>{100*_c_miss/max(ds_today_cost,1e-9):.0f}%</td></tr>
<tr><td>输出 out</td><td align=right>{ds_today_out/1e6:.7f}M</td><td align=right>{100*ds_today_out/max(1,ds_today_tok):.1f}%</td><td align=right>¥{_p_out*1e6:.2f}/M</td><td align=right>¥{_c_out:.2f}</td><td align=right>{100*_c_out/max(ds_today_cost,1e-9):.0f}%</td></tr>
</table>
<div class="meta">口径：token 是实测（官方账单字段）；金额按“账单反推命中价”分摊，miss/out 用仓库价目表。<b>绝对金额以官方账单为准</b>；价目表本身复算不出账单（今日表算 ¥{_cost_tbl:.2f} vs 账单 ¥{ds_today_cost:.2f}，详见 price-reconcile.py）。</div></div>
<div class="card"><div class="meta">DSH 付费请求（{a.hours}h）</div><div class="big">{paid}</div><div class="meta">全部 {total_calls}（本地/免费 {total_calls-paid}）</div></div>
<div class="card"><div class="meta">Cursor 配额（今日 vs 日预算）</div><div class="big" style="color:{'#c00' if off_today > daily_budget else '#080'}">{off_today/1e6:.1f}M</div><div class="meta">预算 {daily_budget/1e6:.1f}M（{THRESH['monthly_quota_tokens']/1e9:.0f}B ÷ {THRESH['days_per_month']}）</div></div>
<div class="card"><div class="meta">Cursor 本小时 / 今日（本地记录数）</div><div class="big">{cur_hour} / {cur_day}</div><div class="meta">阈值 {THRESH['cursor_hour_records']} / {THRESH['cursor_day_records']}</div></div>

<div class="card"><div class="meta">官方 Total token</div><div class="big">{off_sum/1e6:.1f}M</div><div class="meta">DSH-SDK {sdk_sum/1e6:.1f}M ｜ 覆盖 {('%.0f%%' % tot_cov) if tot_cov is not None else '-'}</div></div>
<div class="card" style="border-color:#08c"><div class="meta">DSH 本地累计（projcache 真实值）</div><div class="big">{loc['totals']['total']/1e9:.2f}B</div><div class="meta">未命中 {loc['totals']['uncached']/1e6:.0f}M ｜ 缓存读取 {loc['totals']['cached']/1e9:.2f}B ｜ 命中率 {loc['hit']*100:.2f}%</div></div>
<div class="card" style="border-color:#08c"><div class="meta">DSH 本地增量（对比 {loc['delta']['since'] if loc.get('delta') else '—'}）</div><div class="big">{(loc['delta']['total']/1e6 if loc.get('delta') else 0):.0f}M</div><div class="meta">{('未命中 %.0fM ｜ 缓存 %.0fM' % (loc['delta']['uncached']/1e6, loc['delta']['cached']/1e6)) if loc.get('delta') else '首次运行，明天开始有增量'}</div></div>
</div>
{ds_block}
{official_block}
<h2>按天（近 {a.days} 天，UTC 日，DSH 侧实际 usage）</h2>
{tbl(["日期","调用","新鲜输入","缓存读取","命中率","输出","官方DS花费","占日预算"], day_tr)}
<h2>按会话（近 7 天、调用 ≥3 次、Top 15）</h2>
<div class="meta">口径：<b>会话日志</b>里网关上报的单轮上下文——和上方官方/DSH-SDK 的累计口径不同，
只用来看「哪个会话在活跃、上下文多大」。命中率低多为短会话冷启动，属正常。</div>
{tbl(["会话","标题","调用","新鲜输入","缓存读取","命中率","输出"], sess_tr)}
<h2>按模型（token 总量）</h2>
{tbl(["provider/model","token"], rank(model_agg, 10))}
<h2>缓存命中率按小时（近 {a.hours}h，低于 {THRESH['cache_hit_min']*100:.0f}% 标红）</h2>
{tbl(["小时","新鲜输入","缓存读取","命中率"], hour_tr)}
<h2>DSH 请求按 provider/model（近 {a.hours}h）</h2>
{tbl(["provider/model","请求数"], "".join(f"<tr><td>{k}</td><td class='n'>{v:,}</td><td class='meta'>{'付费' if is_paid(k) else '免费/本地'}</td></tr>" for k, v in sorted(ds.items(), key=lambda x: -x[1])[:12]))}
<h2>Cursor 按天 / 按模型 / 热点时段</h2>
{tbl(["Cursor 按天","条数"], rank(cs["days"], 6))}
{tbl(["Cursor 按模型","条数"], rank(cs["models"], 8))}
{tbl(["Cursor 热点时段","条数"], rank(cs["hours"], 10))}
<div class="meta">单价（CNY/token，按 deepseek-flash）：hit={pf['hit']} miss={pf['miss']} out={pf['out']} ｜ 阈值：小时 {THRESH['cursor_hour_records']} 条 / 日 {THRESH['cursor_day_records']} 条 / 日预算 {daily_budget/1e6:.1f}M token（= 月度 {THRESH['monthly_quota_tokens']/1e9:.1f}B ÷ {THRESH['days_per_month']}） / 命中率 ≥{THRESH['cache_hit_min']*100:.0f}%</div>
</html>"""
    SITE.mkdir(parents=True, exist_ok=True)
    (SITE / "usage.html").write_text(html, encoding="utf-8")

    print(f"  ✅ {SITE/'usage.html'}  ｜ 数据 {OUT/'latest.json'}")
    print(f"  今日 {today_total/1e6:.1f}M / 日预算 {daily_budget/1e6:.1f}M ｜ Cursor 本小时 {cur_hour} / 今日 {cur_day} ｜ DSH 付费 {paid}/{total_calls} ｜ "
          f"缓存命中 {'样本不足' if not ca['sufficient'] else format(ca['hit']*100,'.1f')+'%'} ｜ "
          f"近 {a.days} 天 ¥{tot_cost:.2f}（token {toks['files']} 个文件，重扫 {toks['rescanned']}）"
          + (f" ｜ 官方 {off_sum/1e6:.1f}M vs DSH-SDK {sdk_sum/1e6:.1f}M"
             f"（覆盖 {(100*sdk_sum/off_sum) if off_sum else 0:.0f}%，run {sdk.get('runs',0)}，重扫 {sdk.get('rescanned',0)} 库）"
             if off_days else " ｜ 官方 CSV 未导入"))
    if alerts:
        print("  ⚠️ 告警: " + " / ".join(alerts))
        if a.notify:
            subprocess.run(["/usr/bin/python3", "/home/cx/dptest/tools/feishu-bridge/send.py",
                            "⚠️【用量护栏】" + " / ".join(alerts) + "\n详见 http://127.0.0.1:8300/usage.html"],
                           capture_output=True, timeout=60)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
