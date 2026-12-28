#!/usr/bin/env python3
"""agent-lights.py —— 给「AGNET 资源列表」(agents.html) 生成红黄绿灯

灯的判据（全部来自真源，可复算）：
  每个 AGENT：今天经【付费 provider】的调用次数（DSH 会话记录）
      绿灯 0-20 ｜ 黄灯 21-80 ｜ 红灯 >80
  全局 Cursor（软件自身统计 ai-code-tracking.db）：
      绿灯 小时<800 且 日<8000 ｜ 黄灯 小时<1200 且 日<12000 ｜ 红灯 超过
输出： reviews-site/data/usage-lights.json（页面直接 fetch，无需改 serve.py）
"""
import collections, datetime, glob, json, os, pathlib, re, sqlite3, subprocess

SITE_DATA = pathlib.Path("/home/cx/dptest/reviews-site/data")
SESS = "/home/cx/.dsh-02/sessions/*/*/session.v4.jsonl.zstd"
CUR_DB = pathlib.Path("/home/cx/.cursor/ai-tracking/ai-code-tracking.db")
# 本地零现金：前缀匹配。qwen4 / qwen4-a3b 是本机 llama.cpp（127.0.0.1:8310），
# 旧逻辑用精确集合，qwen4 落进 other 被当成付费（2026-12-13 复算 711 次）。
LOCAL_PREFIX = ("strata", "ollama", "flash-next", "qwen")
TODAY = datetime.date.today()


def titles():
    m = {}
    for f in pathlib.Path("/home/cx/.dsh-02/storages/session_projcache/sessions").glob("*.json"):
        try:
            j = json.loads(f.read_text(errors="replace"))
            t = ((j.get("record") or {}).get("rows") or {}).get("title") or {}
            v = t.get("val") if isinstance(t, dict) else None
            sid = f.stem.replace("session-", "")
            m[sid] = (v or "").strip() or sid[:8]
        except Exception:
            pass
    return m


VENDOR_SPLIT = True   # 2026-10-09 总裁口径：本地不计(只作附注)、cursor 与 deepseek 分开评级 ✓
VENDOR_T = {"cursor": (20, 60), "deepseek": (20, 60), "other": (10, 30)}   # (绿灯上限, 黄灯上限) 每供应商每日


def _vendor(prov: str) -> str:
    p = (prov or "").lower()
    if p.startswith("cursor"): return "cursor"
    if p.startswith("deepseek"): return "deepseek"
    if any(p.startswith(x) for x in LOCAL_PREFIX): return "local"
    return "other"


def per_agent_paid():
    """返回 (会话标题, 供应商) → 今日次数。本地供应商不计。"""
    t = titles()
    cnt = collections.Counter()
    PAIR = re.compile(r'"provider":"([^"]+)"[^\n]{0,300}?"model":"([^"]+)"')
    for f in glob.glob(SESS):
        try:
            if datetime.date.fromtimestamp(os.path.getmtime(f)) < TODAY - datetime.timedelta(days=1):
                continue
            d = subprocess.run(["zstd", "-dc", f], capture_output=True, timeout=30).stdout.decode("utf-8", "replace")
        except Exception:
            continue
        sid = pathlib.Path(f).parts[-2].replace("session-", "")
        name = t.get(sid, sid[:8])
        for line in d.split("\n"):
            m = PAIR.search(line)
            if not m:
                continue
            vend = _vendor(m.group(1))
            if vend == "local":
                continue
            ts = re.findall(r'"time":(\d{13})', line)
            if not ts:
                continue
            dt = datetime.datetime.fromtimestamp(max(int(x) for x in ts) / 1000)
            if dt.date() == TODAY:
                cnt[(name, vend)] += 1
    return cnt


def cursor_now():
    hour = day = 0
    if not CUR_DB.exists():
        return 0, 0
    con = sqlite3.connect(f"file:{CUR_DB}?mode=ro", uri=True, timeout=15)
    now = datetime.datetime.now()
    for (t,) in con.execute("select timestamp from ai_code_hashes"):
        try:
            v = float(t); v = v / 1000 if v > 1e12 else v
            d = datetime.datetime.fromtimestamp(v)
        except Exception:
            continue
        if d.date() == TODAY:
            day += 1
            if d.strftime("%Y-%m-%d %H") == now.strftime("%Y-%m-%d %H"):
                hour += 1
    return hour, day


def light(n, y, r):
    return "green" if n <= y else ("yellow" if n <= r else "red")


def agent_level(vend_counts):
    """各供应商单独套阈值，席位灯取最差一档。阈值不合并、不抬高。"""
    rank = {"green": 0, "yellow": 1, "red": 2}
    worst = "green"
    for vend, n in vend_counts.items():
        y, r = VENDOR_T.get(vend, VENDOR_T["other"])
        lv = light(n, y, r)
        if rank[lv] > rank[worst]:
            worst = lv
    return worst


def main():
    paid = per_agent_paid()
    ch, cd = cursor_now()
    by_agent = collections.defaultdict(collections.Counter)
    for (name, vend), n in paid.items():
        by_agent[name][vend] += n
    agents = []
    for name, vend_counts in sorted(by_agent.items(), key=lambda kv: -sum(kv[1].values())):
        n = sum(vend_counts.values())
        agents.append({"name": name, "paid_calls_today": n, "level": agent_level(vend_counts),
                       "by_vendor": dict(vend_counts),
                       "vendor_rule": "本地不计 ✓；付费按供应商阈值(cursor/deepseek 各 20/60)"})
    cl = "green" if (ch < 800 and cd < 8000) else ("yellow" if (ch < 1200 and cd < 12000) else "red")
    out = {"generated": datetime.datetime.now().isoformat(), "date": TODAY.isoformat(),
           "tree": {"green": "0-20 次/日", "yellow": "21-80 次/日", "red": ">80 次/日"},
           "cursor": {"hour": ch, "day": cd, "level": cl,
                      "rule": "green: 小时<800 且 日<8000 / yellow / red"},
           "agents": agents,
           "global_level": "red" if (cl == "red" or any(a["level"] == "red" for a in agents))
                           else ("yellow" if (cl == "yellow" or any(a["level"] == "yellow" for a in agents)) else "green")}
    SITE_DATA.mkdir(parents=True, exist_ok=True)
    (SITE_DATA / "usage-lights.json").write_text(json.dumps(out, ensure_ascii=False, indent=2))
    print(f"  ✅ 已写 {SITE_DATA/'usage-lights.json'}")
    print(f"  Cursor 本小时 {ch} 条 / 今日 {cd} 条 ⇒ {cl} ｜ 全局 {out['global_level']}")
    for a in agents[:6]:
        print(f"   {a['level']:6s} {a['name'][:24]:24s} 付费 {a['paid_calls_today']:4d} 次/日")


if __name__ == "__main__":
    raise SystemExit(main())
