#!/usr/bin/env python3
"""tools/mem0-ui.py — 知识库人机界面（浏览器）

功能：查询 / 添加 / 批量导入文档 / 查看最近与统计。
后端：本机 mem0 API :8766（共享库 vcompany + 各席私有库）。
纯标准库，无前端构建。
"""
import json
import os
import re
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

API = "http://127.0.0.1:8766"
BASE = "/home/cx/dptest"
PAGE = r"""<!doctype html><html lang="zh"><head><meta charset="utf-8">
<title>知识库 · vcompany</title>
<style>
*{box-sizing:border-box}body{margin:0;font:14px/1.6 -apple-system,Segoe UI,Roboto,"Noto Sans CJK SC",sans-serif;background:#0f1115;color:#e6e8ee}
header{padding:14px 20px;border-bottom:1px solid #232838;display:flex;gap:16px;align-items:center;flex-wrap:wrap}
h1{font-size:16px;margin:0;font-weight:600}
.stat{color:#8b93a7;font-size:12px}
main{max-width:1080px;margin:0 auto;padding:20px}
.card{background:#161a23;border:1px solid #232838;border-radius:10px;padding:14px 16px;margin-bottom:16px}
label{display:block;font-size:12px;color:#8b93a7;margin:8px 0 4px}
input,textarea,select{width:100%;background:#0f1115;border:1px solid #2b3245;color:#e6e8ee;border-radius:8px;padding:8px 10px;font:inherit}
textarea{min-height:88px;resize:vertical}
button{background:#3b82f6;border:0;color:#fff;border-radius:8px;padding:8px 14px;cursor:pointer;font:inherit}
button.ghost{background:#232838}
button:disabled{opacity:.5;cursor:default}
.row{display:flex;gap:10px;flex-wrap:wrap}.row>*{flex:1;min-width:160px}
.hit{border-bottom:1px solid #1e2432;padding:10px 0}
.hit b{color:#7dd3fc;font-weight:500}
.meta{color:#6b7280;font-size:12px}
pre{white-space:pre-wrap;word-break:break-word;margin:6px 0 0}
.pill{display:inline-block;background:#1f2937;color:#9ca3af;border-radius:999px;padding:1px 8px;font-size:11px;margin-right:6px}
</style></head><body>
<header><h1>📚 知识库</h1><span class="stat" id="stat">加载中…</span>
<span style="flex:1"></span><button class="ghost" onclick="loadRecent()">刷新</button></header>
<main>
<div class="card">
  <label>查询（关键词 / 任务号 / 自然语言问题都行）
    <span style="float:right">
      <select id="src" style="width:auto;display:inline-block;padding:2px 8px">
        <option value="">全部来源</option>
        <option value="notask" selected>排除任务流水</option>
        <option value="doc">只看文档</option>
        <option value="ruling">只看裁定</option>
        <option value="correction">只看纠错</option>
        <option value="task">只看任务</option>
      </select>
    </span>
  </label>
  <div class="row"><input id="q" placeholder="例：类脑项目谁负责 / TSK-DEL-0330 / 记忆怎么隔离"
    onkeydown="if(event.key==='Enter')doSearch()">
  <select id="scope" style="max-width:200px"><option value="all">全部（共享+私有）</option>
  <option value="shared">仅共享库</option><option value="private">仅私有库</option></select>
  <button style="max-width:120px" onclick="doSearch()">查询</button></div>
</div>
<div class="card">
  <label>添加一条（长期有效的事实/决定/约定；不要写临时进度）</label>
  <textarea id="text" placeholder="例：以后架构评审必须由陈方柱出 evaluate 意见，不许跳过。"></textarea>
  <div class="row">
    <input id="tags" placeholder="标签，逗号分隔（可空）">
    <select id="addscope"><option value="shared">写入共享库（全公司可见）</option>
    <option value="private">写入私有库（仅该席位）</option></select>
    <input id="owner" placeholder="私有库席位 id（如 chenfangsi）">
  </div>
  <div style="margin-top:10px"><button onclick="doAdd()">写入知识库</button>
  <span class="meta" id="addmsg"></span></div>
</div>
<div class="card">
  <label>批量导入文档（每段一行，或用空行分段；自动切条写入）</label>
  <textarea id="doc" placeholder="粘贴文档内容…"></textarea>
  <div class="row"><input id="docname" placeholder="文档名（作为标签）">
  <input id="chunk" type="number" value="400" placeholder="每段最大字数"></div>
  <div style="margin-top:10px"><button onclick="doDoc()">导入</button>
  <span class="meta" id="docmsg"></span></div>
</div>
<div class="card"><div id="results"></div></div>
</main>
<script>
const S=document.getElementById('scope');
function st(){return document.getElementById('stat');}
async function j(u,o){const r=await fetch(u,o);return r.json();}
async function loadStat(){try{const s=await j('/api/stats');st().textContent=`库内 ${s.points??'—'} 条`;}catch(e){st().textContent='后端不可用';}}
async function doSearch(){
  const q=document.getElementById('q').value.trim(); if(!q) return;
  const box=document.getElementById('results'); box.innerHTML='<span class="meta">查询中…</span>';
  const src=document.getElementById('src').value;
  const r=await j('/api/search?q='+encodeURIComponent(q)+'&scope='+S.value+'&src='+encodeURIComponent(src));
  if(!r.results||!r.results.length){box.innerHTML='<span class="meta">没有命中</span>';return;}
  box.innerHTML=r.results.map((x,i)=>`<div class="hit"><b>${i+1}.</b> ${esc(x.memory)}<div class="meta">score ${x.score}</div></div>`).join('');
}
async function loadRecent(){
  const box=document.getElementById('results'); box.innerHTML='<span class="meta">加载…</span>';
  const r=await j('/api/recent?limit=15');
  box.innerHTML='<div class="meta" style="margin-bottom:8px">最近写入</div>'+((r.items||[]).map(x=>
    `<div class="hit">${esc(x.memory)}<div class="meta">${(x.metadata&&x.metadata.tags||[]).map(t=>`<span class="pill">${t}</span>`).join('')} ${x.user_id||''}</div></div>`).join('')||'<span class="meta">空</span>');
}
async function doAdd(){
  const text=document.getElementById('text').value.trim(); if(!text){alert('内容不能为空');return;}
  const tags=document.getElementById('tags').value.split(',').map(s=>s.trim()).filter(Boolean);
  const scope=document.getElementById('addscope').value;
  const owner=document.getElementById('owner').value.trim();
  document.getElementById('addmsg').textContent='写入中…';
  const r=await j('/api/add',{method:'POST',headers:{'content-type':'application/json'},
    body:JSON.stringify({text,scope,tags,user_id:owner})});
  document.getElementById('addmsg').textContent=r.ok?'✅ 已写入':'❌ '+(r.error||'失败');
  if(r.ok){document.getElementById('text').value='';loadStat();loadRecent();}
}
async function doDoc(){
  const raw=document.getElementById('doc').value; if(!raw.trim()){alert('文档为空');return;}
  const name=document.getElementById('docname').value.trim()||'doc';
  const size=Math.max(120,parseInt(document.getElementById('chunk').value||'400',10));
  const paras=raw.split(/\n\s*\n|\r?\n/).map(s=>s.trim()).filter(s=>s.length>10);
  const chunks=[]; for(const p of paras){ for(let i=0;i<p.length;i+=size) chunks.push(p.slice(i,i+size)); }
  document.getElementById('docmsg').textContent=`切出 ${chunks.length} 段，写入中…`;
  const r=await j('/api/bulk',{method:'POST',headers:{'content-type':'application/json'},
    body:JSON.stringify({items:chunks.map(c=>({text:c,scope:'shared',tags:['doc',name]}))})});
  document.getElementById('docmsg').textContent=r.ok?`✅ 写入 ${r.added} 段`:'❌ 失败';
  loadStat();
}
function esc(s){return String(s||'').replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));}
loadStat();loadRecent();
</script></body></html>"""


def api(path, payload=None):
    url = API + path
    if payload is None:
        req = urllib.request.Request(url, headers={"x-ag-id": "ui"})
    else:
        req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                     headers={"content-type": "application/json", "x-ag-id": "ui"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def load_source(src):
    """读一个注册的数据源：.json 走 root 取数组；.jsonl 逐行。"""
    path = os.path.join(BASE, src["file"])
    if src["file"].endswith(".jsonl"):
        rows = []
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
        return rows
    data = json.load(open(path, encoding="utf-8"))
    root = src.get("root")
    return data.get(root, []) if root else (data if isinstance(data, list) else [])


def flatten(v):
    if isinstance(v, list):
        return [str(x) for x in v]
    if isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False)[:80]
    return "" if v is None else str(v)


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("content-type", ctype)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        from urllib.parse import urlparse, parse_qs
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            if u.path in ("/", "/index.html"):
                return self._send(200, PAGE, "text/html; charset=utf-8")
            if u.path == "/api/stats":
                return self._send(200, json.dumps(api("/stats"), ensure_ascii=False))
            if u.path == "/api/recent":
                n = (q.get("limit") or ["15"])[0]
                # 知识库浏览页需要看见条目；/recent 默认只回 inject=true（总裁审批可注入），
                # 现行库 inject 多为空 ⇒ 页面空白。UI 显式带 include_unapproved=1。
                return self._send(200, json.dumps(
                    api(f"/recent?uids=vcompany&limit={n}&include_unapproved=1"), ensure_ascii=False))
            if u.path == "/api/search":
                body = {"query": (q.get("q") or [""])[0], "scope": (q.get("scope") or ["all"])[0], "limit": 10}
                if body["scope"] in ("private", "all"):
                    body["user_id"] = "vcompany"
                src = (q.get("src") or [""])[0]
                if src == "notask":
                    body["exclude_tags"] = ["task"]
                elif src == "doc":
                    body["include_tags"] = ["doc"]
                elif src == "ruling":
                    body["include_tags"] = ["ruling"]
                elif src == "correction":
                    body["include_tags"] = ["correction"]
                elif src == "task":
                    body["include_tags"] = ["task"]
                return self._send(200, json.dumps(api("/search", body), ensure_ascii=False))
            return self._send(404, json.dumps({"error": "not found"}))
        except Exception as e:
            return self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))

    def do_POST(self):
        n = int(self.headers.get("content-length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}") if n else {}
        try:
            if self.path == "/api/add":
                payload = {"text": body.get("text", ""), "scope": body.get("scope", "shared"), "tags": body.get("tags") or []}
                if payload["scope"] == "private":
                    payload["user_id"] = body.get("user_id") or ""
                    if not payload["user_id"]:
                        return self._send(400, json.dumps({"error": "私有库需要填席位 id"}, ensure_ascii=False))
                return self._send(200, json.dumps(api("/add", payload), ensure_ascii=False))
            if self.path == "/api/bulk":
                return self._send(200, json.dumps(api("/bulk", {"items": body.get("items") or []}), ensure_ascii=False))
            return self._send(404, json.dumps({"error": "not found"}))
        except Exception as e:
            return self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))


if __name__ == "__main__":
    import _cli
    _cli.parse_args(prog="tools/mem0-ui.py", allowed=('--port',),
                    description="tools/mem0-ui.py — 知识库人机界面（浏览器）")
    import sys
    port = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 8767
    print(f"mem0-ui listening http://127.0.0.1:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
