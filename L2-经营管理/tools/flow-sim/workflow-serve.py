#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""workflow-serve —— STEP0 流程引擎的可视化数据服务（端口 8770）

给 WORKFLOW 页面（DSH 3081 侧栏面板 / 或本服务自带的 /）提供三样数据：

    GET /                    自带只读页（面板加载不了时的兜底，也是我自己验收用的）
    GET /api/health          服务与数据根目录
    GET /api/runs            运行列表（含实时状态：还在跑 / 已结束）
    GET /api/run/<id>        一次运行的全量：chain 事件 + exec 判据行 + 交付件清单
    GET /api/run/<id>/file   取单个交付件正文（?node=N3&name=impl.py）
    GET /api/live?run=<id>   增量：只回 tail 事件 + 最近执行行（面板每秒轮询用）

设计取舍（写给审计）：
  * **不做数据库**：真源就是运行目录里的 chain.json / exec.jsonl，服务只读不写。
    审计要能"拿目录自己核"，不能依赖这个服务的任何缓存。
  * **实时靠 mtime**：运行中 chain.json 每写一个事件就落盘一次，服务按 mtime 判断是否在跑，
    不猜、不心跳。超过 STALE_SEC 没动静就标 stale（不标 running，避免"假活"）。
  * **只读**：本服务没有任何写接口，页面上的重放是纯前端按事件回放。
"""
import argparse
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SIM_DIR = os.path.join(ROOT, "data/workflow/sim")
STALE_SEC = 90          # 这么久没有新事件 ⇒ 不算在跑
VERSION = "0.1.1"


def run_dirs():
    out = []
    if not os.path.isdir(SIM_DIR):
        return out
    for name in os.listdir(SIM_DIR):
        p = os.path.join(SIM_DIR, name)
        if os.path.isdir(p) and (os.path.exists(os.path.join(p, "chain.json"))
                                 or os.path.exists(os.path.join(p, "exec.jsonl"))):
            out.append((name, p))
    return out


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def read_jsonl(path):
    rows = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except Exception:
                    pass
    except Exception:
        pass
    return rows


def _subgraph_as_chain(path):
    """子图运行没有 chain.json，只有 subgraph.json —— 视图形状统一，别让页面分两套。"""
    sg = read_json(os.path.join(path, "subgraph.json"), None)
    if not sg:
        return {}
    ev = []
    _rows = sg.get("events") or sg.get("nodes") or []
    for n in _rows:
        ev.append({"type": "NODE_START", "node": n.get("node"), "ts": None})
        ev.append({"type": "NODE_END", "node": n.get("node"), "verdict": n.get("verdict"),
                   "elapsed": n.get("elapsed"), "bytes": n.get("bytes"), "ts": None})
    ev.append({"type": "INSTANCE_END", "final": (_rows or [{}])[-1].get("node"),
               "wall_min": round(sum(n.get("elapsed") or 0 for n in _rows) / 60, 2)})
    return {"events": ev, "nodes_passed": [n["node"] for n in _rows if n.get("verdict") == "pass"],
            "nodes_blocked": [n["node"] for n in _rows if n.get("verdict") != "pass"],
            "subgraph": sg.get("subgraph"), "params_in": sg.get("params_in"), "params_out": sg.get("params_out")}


def summarize(name, path):
    chain = read_json(os.path.join(path, "chain.json"), {}) or _subgraph_as_chain(path)
    events = chain.get("events") or []
    exec_rows = read_jsonl(os.path.join(path, "exec.jsonl"))
    mt = 0.0
    for fn in ("chain.json", "exec.jsonl"):
        f = os.path.join(path, fn)
        if os.path.exists(f):
            mt = max(mt, os.path.getmtime(f))
    age = time.time() - mt if mt else None
    status = "stale"
    if age is not None and age <= STALE_SEC:
        status = "running"
    elif events and events[-1].get("type") in ("INSTANCE_END", "SEGMENT_DONE", "ESCALATE"):
        status = "finished"
    elif events:
        status = "stopped"
    return {
        "id": name,
        "status": status,
        "age_sec": round(age, 1) if age else None,
        "events": len(events),
        "execs": len(exec_rows),
        "passed": chain.get("nodes_passed") or [],
        "blocked": chain.get("nodes_blocked") or [],
        "loops": sum(1 for e in events if e.get("type") == "LOOP"),
        "escalates": sum(1 for e in events if e.get("type") == "ESCALATE"),
        "last_event": events[-1] if events else None,
        "mtime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(mt)) if mt else None,
    }


def load_run(rid):
    path = os.path.join(SIM_DIR, rid)
    if not os.path.isdir(path):
        return None
    chain = read_json(os.path.join(path, "chain.json"), {}) or _subgraph_as_chain(path)
    exec_rows = read_jsonl(os.path.join(path, "exec.jsonl"))
    files = []
    for node in sorted(os.listdir(path)):
        nd = os.path.join(path, node)
        if not os.path.isdir(nd):
            continue
        for fn in sorted(os.listdir(nd)):
            f = os.path.join(nd, fn)
            if os.path.isfile(f) and not fn.startswith("."):
                files.append({"node": node, "name": fn, "bytes": os.path.getsize(f)})
    return {
        "id": rid,
        "summary": summarize(rid, path),
        "chain": chain,
        "exec": exec_rows,
        "files": files,
        "notes": chain.get("notes"),
    }


def read_deliverable(rid, node, name):
    base = os.path.realpath(os.path.join(SIM_DIR, rid))
    f = os.path.realpath(os.path.join(base, node, name))
    if not f.startswith(base + os.sep) or not os.path.isfile(f):
        return None
    try:
        with open(f, encoding="utf-8") as fh:
            return fh.read()[:200000]
    except Exception as e:
        return f"<读不出来：{e}>"


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        p = u.path.rstrip("/") or "/"

        if p == "/":
            return self._send(200, self.page(), "text/html; charset=utf-8")
        if p == "/api/health":
            return self._send(200, {"ok": True, "version": VERSION, "root": SIM_DIR,
                                    "stale_sec": STALE_SEC, "server": "workflow-serve"})
        if p == "/api/runs":
            runs = [summarize(n, d) for n, d in run_dirs()]
            runs.sort(key=lambda r: r.get("mtime") or "", reverse=True)
            return self._send(200, {"runs": runs})
        if p.startswith("/api/run/"):
            rest = p[len("/api/run/"):]
            if rest.endswith("/file"):
                rid = rest[:-len("/file")].strip("/")
                txt = read_deliverable(rid, (q.get("node") or [""])[0], (q.get("name") or [""])[0])
                if txt is None:
                    return self._send(404, {"error": "no such file"})
                return self._send(200, {"text": txt})
            rid = rest.strip("/")
            d = load_run(rid)
            return self._send(200, d) if d else self._send(404, {"error": "no such run"})
        if p == "/api/live":
            rid = (q.get("run") or [""])[0]
            if not rid:
                runs = [summarize(n, d) for n, d in run_dirs()]
                live = [r for r in runs if r["status"] == "running"]
                return self._send(200, {"runs": live})
            d = load_run(rid)
            if not d:
                return self._send(404, {"error": "no such run"})
            ev = d["chain"].get("events") or []
            return self._send(200, {"id": rid, "summary": d["summary"],
                                    "events_tail": ev[-40:], "exec_tail": d["exec"][-10:]})
        return self._send(404, {"error": "not found"})

    def page(self):
        return PAGE


PAGE = """<!doctype html><meta charset="utf-8"><title>WORKFLOW 兜底页</title>
<style>body{font:13px/1.6 -apple-system,system-ui,sans-serif;margin:0;background:#0f1115;color:#d5dae2}
header{padding:10px 14px;background:#171a21;border-bottom:1px solid #262b36;display:flex;gap:12px;align-items:center}
select,button{background:#222833;color:#d5dae2;border:1px solid #333c4a;border-radius:4px;padding:3px 8px;font-size:12px}
.row{display:flex;height:calc(100vh - 44px)}
.col{padding:10px 14px;overflow:auto}
#list{width:280px;border-right:1px solid #262b36}
#main{flex:1}
.ev{font-family:ui-monospace,monospace;font-size:12px;padding:1px 0}
.ok{color:#5ac37a}.bad{color:#e0605e}.dim{color:#7b8494}.esc{color:#e0a24a}
.it{padding:6px 8px;border-radius:4px;cursor:pointer}.it:hover{background:#1b2028}.it.sel{background:#252c39}
</style>
<header><b>WORKFLOW</b><span class="dim">兜底页（3081 面板加载不出来时用这个）</span>
<select id="runs"></select><button id="reload">刷新</button><span id="stat" class="dim"></span></header>
<div class="row"><div class="col" id="list"></div><div class="col" id="main"></div></div>
<script>
let cur=null,timer=null;
async function api(u){const r=await fetch(u,{cache:'no-store'});return r.json()}
async function loadRuns(){const d=await api('/api/runs');const s=document.getElementById('runs');
 s.innerHTML=d.runs.map(r=>`<option value="${r.id}">${r.id} · ${r.status} · 通过${r.passed.length} 红${r.blocked.length}</option>`).join('');
 if(!cur&&d.runs[0]){cur=d.runs[0].id;s.value=cur;show(cur)}} 
async function show(id){const d=await api('/api/run/'+id);if(!d.chain)return;
 document.getElementById('stat').textContent=`状态 ${d.summary.status} · 事件 ${d.summary.events} · 执行 ${d.summary.execs} · 返工 ${d.summary.loops} · 升级 ${d.summary.escalates}`;
 const list=document.getElementById('list');
 list.innerHTML=(d.files.length?d.files:[]).map(f=>`<div class="it" onclick="openFile('${id}','${f.node}','${f.name}')">${f.node}/${f.name} <span class=dim>${f.bytes}B</span></div>`).join('')||'<div class=dim>本次运行没有交付件</div>';
 const ev=(d.chain.events||[]).map(e=>{const t=e.type;const c=t==='BLOCKED'?'bad':t==='ESCALATE'?'esc':t==='NODE_END'?'ok':'dim';
  return `<div class="ev ${c}">${(e.ts||'').slice(0,8)} ${t} ${e.node||''} ${e.verdict||''} ${e.elapsed?e.elapsed+'s':''}</div>`}).join('');
 const ex=(d.exec||[]).map(r=>{const c=r.verdict==='pass'?'ok':'bad';
  return `<div class="ev ${c}">${r.node} ${r.verdict} ${r.bytes||''}B ${r.elapsed_sec||''}s ${(r.judge_out||'').split('\\n').filter(x=>x.includes('✗'))[0]||''}</div>`}).join('');
 document.getElementById('main').innerHTML=`<h3 style="margin:6px 0">事件流</h3>${ev}<h3 style="margin:14px 0 6px">判据</h3>${ex}`}
async function openFile(id,node,name){const d=await api(`/api/run/${id}/file?node=${node}&name=${name}`);
 document.getElementById('main').innerHTML=`<h3>${node}/${name}</h3><pre style="white-space:pre-wrap">${(d.text||'').replace(/[<>&]/g,c=>({'<':'&lt;','>':'&gt;','&':'&amp;'}[c]))}</pre>`}
document.getElementById('runs').onchange=e=>{cur=e.target.value;show(cur)};
document.getElementById('reload').onclick=loadRuns;
loadRuns();timer=setInterval(()=>{if(cur)show(cur);loadRuns()},3000);
</script>"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--host", default="127.0.0.1")
    a = ap.parse_args()
    srv = ThreadingHTTPServer((a.host, a.port), H)
    print(f"workflow-serve v{VERSION} on http://{a.host}:{a.port}  数据根：{SIM_DIR}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
