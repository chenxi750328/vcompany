#!/usr/bin/env python3
"""tools/org-query.py — 编制运行时查询（标准接口的命令行实现）

背景（总裁 2026-11-02）：
  「编制的运行时如何使用未定义清楚，陈小九-Main 连怎么发任务、每个 AG 的后端在跑啥都搞不清楚」
  现在信息散在四处：reports/smartag-roster.json（29 席）、config/dispatch/roster.json（14 席）、
  preset 的 cordis.patch.yml、各后端进程。本工具把这些合成一个查询入口。

子命令：
  seats                      全部席位：姓名/岗位/preset/会话/后端/状态
  seat <ag|姓名>             单席详情（含会话 id、后端、最近活动、当前任务）
  backends                   各后端健康与当前是谁在用
  task <task_id>             任务状态 + 回执三件套是否齐
  who <关键字>               按姓名/岗位/ag 模糊找席

设计原则：**单一真源**——席位与会话来自 reports/smartag-roster.json 交叉 dsh-rpc 实时会话表；
后端来自 config/dispatch/roster.json + preset；状态来自会话是否在跑。
"""
import argparse
import json
import os
import subprocess
import sys

BASE = "/home/cx/dptest"


def _resolve_owner(row):
    """TSK-DEL-0410：负责人字段判据单点在 tools/owner-resolve.py（本文件不再自维护一份）。"""
    import importlib.util as _ilu
    _p = os.path.join(BASE, "tools", "owner-resolve.py")
    try:
        _spec = _ilu.spec_from_file_location("owner_resolve", _p)
        _m = _ilu.module_from_spec(_spec)
        _spec.loader.exec_module(_m)
        return _m.resolve_owner(row)
    except Exception:
        return (row.get("owner_seat") or row.get("owner")), ("owner_seat" if row.get("owner_seat") else ("owner" if row.get("owner") else None))



def run(cmd, timeout=40):
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout).stdout
    except Exception:
        return ""


def load_json(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return default if default is not None else {}


def live_sessions():
    """实时会话：{sid: {title, running, preset}}"""
    out = run(f"cd {BASE} && node tools/dsh-rpc.mjs list", 45)
    rows = {}
    for line in out.splitlines():
        f = line.split("\t")
        if len(f) >= 5 and f[0].startswith("session-"):
            title = f[-1].strip()
            running = any("running=true" in x for x in f)
            preset = next((x.split("=", 1)[1] for x in f if x.startswith("preset=")), "")
            rows[f[0]] = {"title": title, "running": running, "preset": preset}
    return rows


def load_resolver():
    import importlib.util
    spec = importlib.util.spec_from_file_location("orgresolve", f"{BASE}/tools/org-resolve.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_roster():
    r = load_json(f"{BASE}/reports/smartag-roster.json", {"agents": []})
    return r.get("agents", [])


def load_dispatch():
    d = load_json(f"{BASE}/config/dispatch/roster.json", {"ags": []})
    return {a["id"]: a for a in d.get("ags", [])}


def preset_backend(ag_id):
    """从 preset 的 cordis.patch.yml 里读该席位配的 provider/model。"""
    home = os.path.expanduser("~")
    for d in (f"{home}/dsh-bundles/vcompany-{ag_id}", f"{home}/dsh-bundles/vcompany-{ag_id}-dp"):
        f = os.path.join(d, "cordis.patch.yml")
        if not os.path.exists(f):
            continue
        txt = open(f, encoding="utf-8", errors="replace").read()
        prov = next((ln.split(":", 1)[1].strip() for ln in txt.splitlines() if ln.strip().startswith("provider:")), "")
        model = next((ln.split(":", 1)[1].strip() for ln in txt.splitlines() if ln.strip().startswith("model:")), "")
        return f"{prov}/{model}" if prov or model else ""
    return ""


_proj_cache = {}


def session_projections(sid):
    """运行时真相：网关原生 session/projections（不激活 agent，不读日志）。"""
    if not sid:
        return {}
    if sid in _proj_cache:
        return _proj_cache[sid]
    out = run(
        f"cd {BASE} && node tools/dsh-rpc.mjs call --method session/projections "
        f"--args '{{\"sessionId\":\"{sid}\"}}'",
        40,
    )
    data = {}
    try:
        start = out.find("{")
        data = json.loads(out[start:]) if start >= 0 else {}
    except Exception:
        data = {}
    vals = data.get("values") or {}
    _proj_cache[sid] = vals
    return vals


def measured_backend(sid):
    """实测后端：modelSelection 投影的 lastUsed（服务端物化值，不是日志解析）。"""
    vals = session_projections(sid)
    sel = (vals.get("modelSelection") or {}).get("lastUsed") or (vals.get("modelSelection") or {}).get("next")
    if not sel:
        return ""
    return f"{sel.get('provider','')}/{sel.get('model','')}"


def seat_view(a, live, disp, resolved="", source=""):
    sid = (a.get("session") or "").strip()
    s = live.get(sid)
    d = disp.get(a["ag"], {})
    return {
        "ag": a["ag"],
        "name": a.get("display", ""),
        "role": a.get("orgRole") or d.get("seat") or "",
        "preset": a.get("preset") or "",
        "session_id": sid,
        "session_title": (s or {}).get("title", ""),
        "running": bool((s or {}).get("running")),
        "backend_configured": d.get("backend") or a.get("backend") or preset_backend(a["ag"]),
        "backend_measured": measured_backend(sid) if sid else "",
        "backend_resolved": resolved,
        "backend_source": source,
        "l1": a.get("l1Status", ""),
    }


def cmd_seats(args):
    live, disp = live_sessions(), load_dispatch()
    res = load_resolver()
    routes = json.load(open(f"{BASE}/config/dispatch/routes.json", encoding="utf-8"))
    health = res.health(routes, force=True)
    rows = []
    for a in load_roster():
        r = res.resolve(a["ag"], routes, health, getattr(args, "tier", None))
        rows.append(seat_view(a, live, disp, r["backend"] or "", r["source"]))
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return 0
    print(f"{'AG':<14}{'姓名':<10}{'岗位':<10}{'preset':<6}{'会话':<6}{'状态':<8}{'实测（真在跑）':<28}{'解析（该用谁）':<26}")
    print("-" * 92)
    for r in sorted(rows, key=lambda x: (x["role"] or "zz", x["ag"])):
        print(
            f"{r['ag'][:13]:<14}{r['name'][:9]:<10}{(r['role'] or '-')[:9]:<10}"
            f"{'✅' if r['preset'] else '❌':<6}{'✅' if r['session_id'] else '❌':<6}"
            f"{('运行中' if r['running'] else ('空闲' if r['session_id'] else '无会话')):<8}"
            f"{(r['backend_measured'] or '—')[:26]:<28}{(r['backend_resolved'] or '—')[:24]:<26}"
        )
    n_no_sess = sum(1 for r in rows if not r["session_id"])
    n_no_role = sum(1 for r in rows if not r["role"])
    n_no_l1 = sum(1 for r in rows if str(r["l1"]).startswith("miss"))
    meas = sum(1 for r in rows if r.get("backend_measured"))
    print(f"\n合计 {len(rows)} 席：无会话 {n_no_sess}｜岗位未定义 {n_no_role}｜L1 缺失 {n_no_l1}｜后端有实测值 {meas}")
    return 0


def cmd_seat(args):
    live, disp = live_sessions(), load_dispatch()
    key = args.key.lower()
    hit = [a for a in load_roster() if key in a["ag"].lower() or key in (a.get("display") or "").lower()]
    if not hit:
        print(f"找不到席位：{args.key}")
        return 1
    res = load_resolver()
    routes = json.load(open(f"{BASE}/config/dispatch/routes.json", encoding="utf-8"))
    health = res.health(routes, force=True)
    for a in hit:
        rr = res.resolve(a["ag"], routes, health, None)
        r = seat_view(a, live, disp, rr["backend"] or "", rr["source"])
        print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0


def cmd_backends(args):
    live, disp = live_sessions(), load_dispatch()
    res = load_resolver()
    routes = json.load(open(f"{BASE}/config/dispatch/routes.json", encoding="utf-8"))
    health = res.health(routes, force=True)
    print("== 后端健康 ==")
    for name, st in health.items():
        print(f"  {name:<20}{'✅ 可用' if st['ok'] else '❌ 不可用':<10}HTTP {st['code']:<5}{st.get('kind',''):<12}{st.get('cost','')}")
    print("\n== 席位实际分布（按实测；无会话按解析）==")
    counts = {}
    for a in load_roster():
        sid = (a.get("session") or "").strip()
        measured = measured_backend(sid) if sid else ""
        r = res.resolve(a["ag"], routes, health, None)
        key = measured or (f"（解析）{r['backend']}" if r["backend"] else "（未定）")
        counts.setdefault(key, []).append(a.get("display", a["ag"]))
    for k, who in sorted(counts.items(), key=lambda kv: -len(kv[1])):
        print(f"  {k:<40}{len(who):>2} 席  {', '.join(who[:5])}{'…' if len(who) > 5 else ''}")
    return 0


def cmd_runtime(args):
    """一屏看全运行时：席位 / 会话 / 状态 / 实测后端 / 解析后端 / 一致"""
    live, disp = live_sessions(), load_dispatch()
    res = load_resolver()
    routes = json.load(open(f"{BASE}/config/dispatch/routes.json", encoding="utf-8"))
    health = res.health(routes, force=True)
    rows = []
    for a in load_roster():
        sid = (a.get("session") or "").strip()
        s = live.get(sid)
        measured = measured_backend(sid) if sid else ""
        r = res.resolve(a["ag"], routes, health, None)
        resolved = r["backend"] or ""
        def fam(v):
            if not v:
                return ""
            h = v.split("/")[0].lower()
            return "local" if h in ("ollama", "local", "27b", "llama", "llama-server") else ("cursor" if h.startswith("cursor") else h)
        state = "运行中" if (s or {}).get("running") else ("空闲" if sid else "无会话")
        same = ("✅" if fam(measured) == fam(resolved) else "⚠") if measured else "—"
        rows.append((a.get("display", a["ag"]), a["ag"], sid, state, measured or "—", resolved or "—", same))
    if args.json:
        print(json.dumps([dict(zip(["name","ag","session","state","measured","resolved","match"], r)) for r in rows],
                         ensure_ascii=False, indent=1))
        return 0
    print(f"{'姓名':<10}{'会话':<38}{'状态':<8}{'实测后端':<32}{'解析后端':<32}一致")
    print("-" * 128)
    for n, ag, sid, st, m, rs, same in sorted(rows):
        print(f"{n[:9]:<10}{(sid or '—')[:36]:<38}{st:<8}{m[:30]:<32}{rs[:30]:<32}{same}")
    print(f"\n采集时间 {__import__('datetime').datetime.now().strftime('%F %T')}｜后端健康 "
          + " ".join(f"{k}:{'OK' if v['ok'] else 'DOWN'}" for k, v in health.items()))
    return 0


def cmd_task(args):
    reg = f"{BASE}/data/task-registry.jsonl"
    last = None
    try:
        for line in open(reg, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("id") == args.task_id:
                last = r
    except Exception:
        pass
    if not last:
        print(f"台账里没有 {args.task_id}")
        return 1
    # TSK-DEL-0410：owner 字段双轨归一 —— 判据单点在 tools/owner-resolve.py。
    # 历史行里有 13 行只写了 owner（无 owner_seat），过去按 owner_seat 读就判「无主」；
    # 这里统一「优先 owner_seat，缺则回落 owner」，并在回落时显式打 [legacy-owner]，
    # 让「历史字段」和「这张单真的没主」能被区分开（不是静默取其一）。
    _resolved, _src = _resolve_owner(last)
    out_obj = {k: last.get(k) for k in ("id", "title", "status", "owner_seat", "category", "updated_ts")}
    out_obj["owner_seat"] = _resolved
    print(json.dumps(out_obj, ensure_ascii=False, indent=1))
    if _src and _src != "owner_seat":
        print(f"[legacy-owner] 该行只有 {_src}={_resolved}，无 owner_seat（历史字段，建议下轮追加行补齐）")
    out = run(f"cd {BASE} && python3 tools/check-receipt.py --task {args.task_id} 2>&1", 30)
    print(out.strip())
    return 0


def cmd_check(args):
    """一致性校验：实测 vs 解析 vs 配置；列不一致的席位。"""
    live, disp = live_sessions(), load_dispatch()
    res = load_resolver()
    routes = json.load(open(f"{BASE}/config/dispatch/routes.json", encoding="utf-8"))
    health = res.health(routes, force=True)
    bad, ok_n, no_sess = [], 0, 0
    for a in load_roster():
        sid = (a.get("session") or "").strip()
        r = res.resolve(a["ag"], routes, health, None)
        resolved = r["backend"] or ""
        measured = measured_backend(sid) if sid else ""
        cfg = disp.get(a["ag"], {}).get("backend") or a.get("backend") or ""
        if not sid:
            no_sess += 1
            continue
        if not measured:
            bad.append((a["ag"], a.get("display", ""), "无请求记录", cfg, resolved))
            continue
        # 归一：local/xxx 与 ollama/xxx 视为同一族
        def fam(v):
            """归一后端族：ollama/local/27b 都是本机 27B；其余按 provider 名。"""
            if not v:
                return ""
            head = v.split("/")[0].lower()
            if head in ("ollama", "local", "27b", "llama", "llama-server"):
                return "local"
            if head.startswith("cursor"):
                return "cursor"
            return head
        if fam(measured) == fam(resolved):
            ok_n += 1
        else:
            bad.append((a["ag"], a.get("display", ""), measured, cfg, resolved))
    print(f"一致性校验：{ok_n} 席一致｜{len(bad)} 席不一致｜{no_sess} 席无会话（用解析值）")
    if bad:
        print(f"\n{'AG':<16}{'姓名':<10}{'实测':<32}{'配置(旧)':<16}{'解析'}")
        print("-" * 92)
        for b in bad:
            print(f"{b[0][:15]:<16}{b[1][:9]:<10}{str(b[2])[:31]:<32}{str(b[3])[:15]:<16}{b[4]}")
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s1 = sub.add_parser("seats"); s1.add_argument("--json", action="store_true")
    s1.add_argument("--tier", choices=["probe", "short", "deep"]); s1.set_defaults(fn=cmd_seats)
    s2 = sub.add_parser("seat"); s2.add_argument("key"); s2.set_defaults(fn=cmd_seat)
    s3 = sub.add_parser("backends"); s3.set_defaults(fn=cmd_backends)
    s4 = sub.add_parser("task"); s4.add_argument("task_id"); s4.set_defaults(fn=cmd_task)
    s5 = sub.add_parser("check"); s5.set_defaults(fn=cmd_check)
    s6 = sub.add_parser("runtime"); s6.add_argument("--json", action="store_true"); s6.set_defaults(fn=cmd_runtime)
    a = ap.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
