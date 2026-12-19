#!/usr/bin/env python3
"""model-change-audit · 会话模型变更审计（只读 · 不碰任何会话数据）

问题（总裁 2026-11-24 03:00）：「我手工配置的模型，你为何老是自动给我改成 dp flash」
要回答"谁在什么时候把哪个会话的模型改成了什么"，只有会话日志里的事件是真源：
  · `model/selection` 记录 = 模型被选定/切换的那一刻（provider/model/reasoningEffort）
  · `request/header`    = 每次请求实际用的 provider/model（交叉校对）
本工具把两者都读出来，逐个会话重建模型时间线，并把切换**归因**：
  · auto-failover  —— 与 reports/auto-failover.jsonl 里的记录同 sid 且时间差 ≤ TOL 秒
  · manual/unknown —— 找不到任何自动机制记录的那次变更（就是"被谁手工改了"）

用法：
  python3 tools/model-change-audit.py                 # 近 7 天全部变更
  python3 tools/model-change-audit.py --days 2
  python3 tools/model-change-audit.py --sid <sid>     # 单会话全量时间线
  python3 tools/model-change-audit.py --into-flash    # 只看"变成 flash"的那些
  python3 tools/model-change-audit.py --json
真值口径（2026-11-24 CTO/DP 定案，VP 04:04 要求必须先定死才准用数字）：
  · 「会话当前模型」唯一真值 = DSH 实时投影 session/list → items[].projections.values.modelSelection
    （lastUsed = 最近一次真正生效的选择；next = 下次请求将用的）。**--live 直接读它，不猜。**
  · 「每请求实际后端」唯一真源 = llm-proxy 的 REQLOG（model/ua/lane/ts）。
  · 本工具默认输出（model/selection 重建）= 「选择变更时间线」，**不是**每请求后端；
    压缩/记忆抽取/子代理是旁路调用，自带模型、不跟随会话选择（实测 27b-128k / 27b-16k）。
  · 三者不可互相替代：拿选择当后端 = 2026-11-24 03:56 那次误判的成因。

用法：
  python3 tools/model-change-audit.py --live          # 实时读 DSH：每个会话的当前模型（真值）
退出码：0 正常（有变更也 0）；2 用法错
"""
import glob
import json
import os
import subprocess
import sys
import time

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

DSH_HOME = os.environ.get("DSH_HOME") or os.path.expanduser("~/.dsh-02")
LEDGER = "/home/cx/dptest/reports/auto-failover.jsonl"
TOL = 180  # 秒：台账与日志的时间容差


def load_failover():
    rows = []
    if not os.path.isfile(LEDGER):
        return rows
    with open(LEDGER, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            r["_t"] = r.get("at") or 0
            rows.append(r)
    return rows


def session_logs(sid=None):
    """sid 给了 ⇒ 只读该会话（目录名是 session-<完整sid>）；否则全部。"""
    sid = (sid or "").removeprefix("session-")
    pat = f"session-{sid}*" if sid else "session-*"
    out = []
    for p in glob.glob(os.path.join(DSH_HOME, "sessions", "*", pat, "session.v4.jsonl.zstd")):
        out.append(p)
    return sorted(out)


def sid_of(path):
    return os.path.basename(os.path.dirname(path))


def scan_session(path, since_ts):
    """返回 [(t, provider, model, source)]，只保留 since_ts 之后的记录。"""
    ev = []
    try:
        proc = subprocess.Popen(["zstd", "-dc", path], stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL)
    except FileNotFoundError:
        return ev
    assert proc.stdout is not None
    for raw in proc.stdout:
        if not raw:
            continue
        # 粗筛：只解析可能含模型的行，避免整篇 JSON 解析
        head = raw[:200]
        if b"model/selection" not in head and b"request/header" not in head:
            continue
        try:
            d = json.loads(raw)
        except Exception:
            continue
        t = d.get("type")
        data = d.get("data") or {}
        ts = (d.get("time") or 0) / 1000.0
        if t == "model/selection":
            ev.append((ts, data.get("provider"), data.get("model"), "model/selection"))
        elif t == "request/header":
            cfg = (data.get("header") or {}).get("config") or {}
            if cfg.get("provider") or cfg.get("model"):
                ev.append((ts, cfg.get("provider"), cfg.get("model"), "request/header"))
    proc.stdout.close()
    proc.wait()
    return [e for e in ev if e[0] >= since_ts]


def attribute(sid, ts, provider, model, fail_rows):
    best = None
    for r in fail_rows:
        if not r.get("sid") or sid not in str(r.get("sid")):
            continue
        dt = abs((r.get("_t") or 0) - ts)
        if dt <= TOL and (best is None or dt < best[0]):
            best = (dt, r)
    if best:
        r = best[1]
        return f"auto-failover({r.get('action')})", r
    return "manual/unknown", None


def _dsh_rpc(url, token, endpoint, args):
    """最小 RPC 客户端（协议见 tools/dsh02-check-roster.py 头注释）。"""
    import http.cookiejar, urllib.request, uuid
    cj = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    try:
        op.open("%s/?token=%s" % (url, token), timeout=20).read()
    except Exception:
        pass
    body = {"type": "client-request", "rpcId": str(uuid.uuid4()),
            "method": endpoint, "payload": {"args": args}}
    req = urllib.request.Request("%s/api/%s" % (url, endpoint),
                                 data=json.dumps(body).encode(),
                                 headers={"content-type": "application/json"}, method="POST")
    with op.open(req, timeout=60) as resp:
        out = json.loads(resp.read())
    return (out.get("result") or {})


def live_models(only_sids=None):
    """实时读 DSH session/list，返回每个会话的「当前模型」真值。

    真值字段：items[].projections.values.modelSelection = {lastUsed:{provider,model}, next:{...}}
    """
    u = (os.environ.get("DSH_URL") or open(os.path.join(DSH_HOME, "url.txt")).read().strip())
    m = __import__("re").search(r"(https?://[^/]+).*?token=([A-Za-z0-9_-]+)", u)
    if not m:
        raise SystemExit("拿不到 DSH url/token：%s" % u[:60])
    base, token = m.group(1), m.group(2)
    res = _dsh_rpc(base, token, "session/list", {"_request": {}})
    # 实测返回外形：{"ok":true,"value":{"items":[...]}}（0.2.x）；兼容平铺写法
    val = res.get("value") if isinstance(res.get("value"), dict) else res
    items = (val or {}).get("items") or []
    rows = []
    for it in items:
        sid = it.get("sessionId") or it.get("id") or ""
        if only_sids and not any(s in sid for s in only_sids):
            continue
        proj = ((it.get("projections") or {}).get("values") or {})
        ms = proj.get("modelSelection") or {}
        lu = ms.get("lastUsed") or {}
        nx = ms.get("next") or {}
        rows.append({"sid": sid, "title": (it.get("title") or "")[:28],
                     "running": it.get("running"),
                     "last_provider": lu.get("provider"), "last_model": lu.get("model"),
                     "next_provider": nx.get("provider"), "next_model": nx.get("model"),
                     "ts": time.strftime("%F %T")})
    return rows


def main():
    ap = _UP(description="会话模型变更审计（只读）")
    ap.add_argument("--days", type=float, default=7)
    ap.add_argument("--sid", default=None)
    ap.add_argument("--into-flash", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--live", action="store_true",
                    help="实时读 DSH session/list 的 modelSelection（当前模型真值），不做日志重建")
    ap.add_argument("--sids", default=None, help="逗号分隔的 sid 片段，配合 --live 过滤")
    ap.add_argument("--include-request-header", action="store_true",
                    help="也统计 request/header（每步都有，很吵；默认只用 model/selection）")
    a = ap.parse_args()

    if a.live:
        only = [x.strip() for x in (a.sids or "").split(",") if x.strip()] or None
        rows = live_models(only)
        if a.json:
            print(json.dumps({"truth_field": "session/list→projections.values.modelSelection",
                              "rows": rows}, ensure_ascii=False, indent=1))
            return 0
        print("真值字段：DSH session/list → projections.values.modelSelection（lastUsed/next）")
        print("说明：lastUsed=最近一次生效的选择，next=下次请求将用的；本表**不是**每请求后端（那看 llm-proxy REQLOG）")
        print(f"{'会话':22} {'运行':4} {'lastUsed':34} {'next':34} 标题")
        for r in rows:
            lu = f"{r['last_provider']}/{r['last_model']}"
            nx = f"{r['next_provider']}/{r['next_model']}"
            flag = "RUN " if r["running"] else "-   "
            print(f"{r['sid'][-22:]:22} {flag} {lu[:34]:34} {nx[:34]:34} {r['title']}")
        print(f"共 {len(rows)} 个会话（时间 {time.strftime('%F %T')}）")
        return 0

    since = time.time() - a.days * 86400
    fail_rows = load_failover()
    logs = session_logs(a.sid)

    results = []
    for path in logs:
        sid = sid_of(path)
        ev = scan_session(path, since)
        if not a.include_request_header:
            ev = [e for e in ev if e[3] == "model/selection"]
        if not ev:
            continue
        ev.sort(key=lambda x: x[0])
        # 相邻去重：只在 (provider, model) 变化时算一次变更
        prev = None
        for ts, prov, model, src in ev:
            key = (prov, model)
            if key == prev:
                continue
            prev = key
            cause, row = attribute(sid, ts, prov, model, fail_rows)
            results.append({
                "sid": sid, "time": time.strftime("%m-%d %H:%M:%S", time.localtime(ts)),
                "ts": ts, "provider": prov, "model": model, "source": src,
                "cause": cause, "ledger_action": (row or {}).get("action"),
                "ledger_from": (row or {}).get("from"), "ledger_to": (row or {}).get("to"),
            })

    if a.into_flash:
        results = [r for r in results if (r["model"] or "").lower().endswith("flash")
                   or "deepseek-flash" in (r["model"] or "")]
    results.sort(key=lambda r: r["ts"])

    if a.json:
        print(json.dumps(results, ensure_ascii=False, indent=1))
    else:
        print("口径（2026-11-24 CTO/DP 更正，VP 指出读数可能不可靠）：")
        print("  · 本工具读的是 DSH 的 model/selection 事件 = 【会话选择变更】（意图），")
        print("    与 DSH 实时投影 session/list→projections.values.modelSelection(lastUsed/next) 一致；")
        print("  · 它 **不是** 每请求实际后端：压缩/记忆抽取/子代理是旁路调用，自带模型、不跟随会话选择")
        print("    （实测 03:50–03:57 代理持续收到 model=qwen3.8:27b-128k / 27b-16k 的旁路请求）。")
        print("  · 每请求实际后端唯一真源 = llm-proxy 的 REQLOG（model/ua/lane/ts）。")
        print(f"审计窗口：近 {a.days} 天｜会话日志 {len(logs)} 个｜模型选择记录 {len(results)} 条")
        for r in results:
            print(f"  {r['time']}  {r['sid'][:24]:24}  → {r['provider']}/{r['model']:<24}  {r['cause']}")
        flash = [r for r in results if "flash" in (r["model"] or "")]
        auto = [r for r in flash if r["cause"].startswith("auto-failover")]
        print("  ⚠️ 上面这些是【选择变更次数】，不是【多少请求跑在 flash 上】；两者不可互换。")
        print(f"\n变成 flash 的 {len(flash)} 条：自动机制 {len(auto)} 条 / 非自动（人工或未知）{len(flash)-len(auto)} 条")
    return 0


if __name__ == "__main__":
    sys.exit(main())
