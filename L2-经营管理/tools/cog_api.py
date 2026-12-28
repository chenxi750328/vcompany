#!/usr/bin/env python3
"""cog-api.py — COG MVP 的进程边界（HTTP），供 DSH 插件 / CLI / 脚本调用。

为什么要有这一层（与 mem0-api 同理）：
  · DSH 插件是 Node，COG 端口实现在 Python → 只能走 HTTP
  · 多个会话并发调用同一套索引，需要单点串行 + 审计

接口（全部 JSON，X-AG-ID 必填）：
  GET  /health
  POST /ingest   {path, scope?, root?}          → 切片入库（带溯源）
  POST /recall   {query, k?, scope?}            → 命中 + provenance
  POST /render   {query, budget_tokens?}        → 注入文本（带预算硬顶 + 标注非指令）
  POST /distill  {text, write?, scope?}         → 抽事实（LLM，离线）；write=true 则落库
  POST /tombstone{id, reason}
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import sqlite3
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

sys.path.insert(0, "/home/cx/dptest")
from tools.cog.pipeline import CogPipeline  # noqa: E402
from tools.cog.adapters.flash_distiller import LLMDistiller  # noqa: E402

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

LOCK = threading.Lock()
MEM0_BASE = os.environ.get("MEM0_API", "http://127.0.0.1:8766").rstrip("/")
COG_DB = os.path.expanduser("~/.cog/cog.db")


def cog_db():
    os.makedirs(os.path.dirname(COG_DB), exist_ok=True)
    db = sqlite3.connect(COG_DB, check_same_thread=False)
    db.execute("CREATE TABLE IF NOT EXISTS chunks(key TEXT, mid TEXT, kind TEXT, created_at TEXT)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_chunks_key ON chunks(key)")
    db.commit()
    return db


def replace_chunks(key: str, new_ids: list[str], caller: str) -> int:
    """同一 key 重新入库时：把旧版本切片标记失效（tombstone），再登记新切片。"""
    if not key:
        return 0
    db = cog_db()
    olds = [r[0] for r in db.execute("SELECT mid FROM chunks WHERE key=?", (key,)).fetchall()]
    killed = 0
    for mid in olds:
        try:
            req = urllib.request.Request(MEM0_BASE + "/tombstone",
                                         data=json.dumps({"id": mid, "reason": f"replaced by new version of {key}"}).encode(),
                                         headers={"content-type": "application/json", "x-ag-id": caller})
            urllib.request.urlopen(req, timeout=30).read()
            killed += 1
        except Exception:
            pass
    db.execute("DELETE FROM chunks WHERE key=?", (key,))
    import datetime
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    for mid in new_ids:
        db.execute("INSERT INTO chunks(key, mid, kind, created_at) VALUES(?,?,?,?)", (key, mid, "chunk", now))
    db.commit()
    db.close()
    return killed
AUDIT = os.path.expanduser("~/.cog/api-audit.log")
DISTILLER = LLMDistiller()


def audit(caller: str, op: str, detail: str) -> None:
    try:
        os.makedirs(os.path.dirname(AUDIT), exist_ok=True)
        with open(AUDIT, "a", encoding="utf-8") as f:
            f.write(f"{__import__('datetime').datetime.now().isoformat(timespec='seconds')}\tcaller={caller}\top={op}\t{detail}\n")
    except Exception:
        pass


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code: int, obj) -> None:
        body = (json.dumps(obj, ensure_ascii=False) if not isinstance(obj, str) else obj).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("access-control-allow-origin", "*")
        self.send_header("access-control-allow-headers", "content-type, x-ag-id")
        self.send_header("access-control-allow-methods", "GET, POST, OPTIONS")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("access-control-allow-origin", "*")
        self.send_header("access-control-allow-headers", "content-type, x-ag-id")
        self.send_header("access-control-allow-methods", "GET, POST, OPTIONS")
        self.send_header("access-control-max-age", "600")
        self.send_header("content-length", "0")
        self.end_headers()

    def do_GET(self):
        if urlparse(self.path).path == "/rules":
            try:
                d = json.load(open("/home/cx/dptest/rules/registry.json", encoding="utf-8"))
            except Exception as e:
                return self._send(500, {"error": str(e)[:120]})
            rules = d.get("rules", [])
            from collections import Counter
            # 落地生效三问（总裁 2026-11-24）：prompt 里放了什么 / 手册里放了什么 / 实际 AG context 检查结果
            _eff = {}
            try:
                _e = json.load(open("/home/cx/dptest/reports/rules-effectiveness.json", encoding="utf-8"))
                _eff = {x["id"]: x for x in _e.get("rules", [])}
                _esum = _e.get("summary") or {}
            except Exception as _ex:
                _esum = {"error": str(_ex)[:120]}
            # 真实 per-AG 实测（2026-11-24 15:24 从各会话日志的 system/message 里掏出来的原文）：
            # 「已批 40 条全进注入件」只是**文件投影**，不等于任何 AG 的 prompt 里真有 —— 看板必须显示实测。
            _measured = {}
            _mseats = {}
            _msum = {}
            try:
                _m = json.load(open("/home/cx/dptest/reports/ag-prompt-real.json", encoding="utf-8"))
                for row in _m.get("rows", []):
                    if row.get("state") != "ok":
                        continue
                    seat = f"{row.get('seat')}/{row.get('clone')}"
                    _mseats[seat] = {"count": row.get("rule_count") or 0, "turn": row.get("turn")}
                    for rid in (row.get("rule_ids") or []):
                        _measured.setdefault(rid, []).append(seat)
                _msum = {"seats": len(_mseats),
                         "with_40": sum(1 for v in _mseats.values() if v["count"] >= 40),
                         "with_27": sum(1 for v in _mseats.values() if v["count"] == 27),
                         "with_0": sum(1 for v in _mseats.values() if v["count"] == 0),
                         "generated_at": _m.get("generated_at")}
            except Exception as _mx:
                _msum = {"error": str(_mx)[:120]}
            body = json.dumps({"total": len(rules),
                               "effectiveness_summary": _esum,
                               "measured_summary": _msum,
                               "measured_seats": _mseats,
                               "by_kind": dict(Counter(r.get("kind") for r in rules)),
                               "by_status": dict(Counter(r.get("status") for r in rules)),
                               "rules": [{"id": r.get("id"), "status": r.get("status"), "scope": r.get("scope"),
                                          "text": r.get("text"), "kind": r.get("kind"),
                                          "enforcement": r.get("enforcement") or "",
                                          "split_pending": r.get("split_pending") or None,
                                          "effective_from": r.get("effective_from"),
                                          "approved_by": r.get("approved_by"), "approved_at": r.get("approved_at"),
                                          "source": r.get("source"),
                                          "landing": _eff.get(r.get("id")),
                                          "measured_in": _measured.get(r.get("id"), [])}
                                         for r in sorted(rules, key=lambda x: x.get("id", ""))]},
                              ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json; charset=utf-8")
            self.send_header("access-control-allow-origin", "*")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if urlparse(self.path).path == "/health":
            return self._send(200, {"ok": True, "service": "cog-api"})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        n = int(self.headers.get("content-length") or 0)
        try:
            d = json.loads(self.rfile.read(n).decode() or "{}")
        except Exception:
            return self._send(400, {"error": "bad json"})
        caller = self.headers.get("x-ag-id") or "anonymous"
        path = urlparse(self.path).path
        uid = d.get("user_id") or caller
        scope = d.get("scope") or "seat"
        p = CogPipeline(scope=scope, user_id=uid)
        try:
            if path == "/rules/decision":
                rid = d.get("id")
                decision = (d.get("decision") or "").lower()
                if not rid or decision not in ("approve", "reject"):
                    return self._send(400, {"error": "需要 id + decision=approve|reject"})
                flag = "--approve" if decision == "approve" else "--reject"
                cmd = ["/usr/bin/python3", "/home/cx/dptest/tools/rules-approve.py", flag, rid,
                       "--by", str(d.get("by") or "总裁"), "--evidence", str(d.get("evidence") or "工作台批注")]
                try:
                    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
                except Exception as e:
                    return self._send(500, {"error": str(e)[:120]})
                if r.returncode != 0:
                    return self._send(400, {"error": (r.stderr or r.stdout)[-200:]})
                audit(caller, "rules_decision", f"{rid} {decision}")
                return self._send(200, {"ok": True, "id": rid, "decision": decision,
                                        "out": (r.stdout or "").strip()[-160:]})
            if path == "/ingest":
                # 复用已存文件：给 id/hash，服务端从 blob 取内容再切，不用重新上传
                if d.get("id") or d.get("hash"):
                    q = f"/file/get?id={d.get('id') or ''}&hash={d.get('hash') or ''}"
                    try:
                        f = json.loads(urllib.request.urlopen(
                            urllib.request.Request(MEM0_BASE + q, headers={"x-ag-id": caller}), timeout=60).read())
                    except Exception as e:
                        return self._send(404, {"error": f"未找到文件: {str(e)[:80]}"})
                    ct = str(f.get("content_type") or "")
                    if not (ct.startswith("text/") or "json" in ct or "markdown" in ct):
                        return self._send(400, {"error": f"该文件类型不可切片: {ct}（二进制只能存，不能建文本索引）"})
                    import base64 as _b64
                    text = _b64.b64decode(f.get("base64") or "").decode("utf-8", errors="replace")
                    with LOCK:
                        r = p.ingest_text(text, str(f.get("key") or f.get("id")))
                        killed = replace_chunks(str(f.get("key") or ""), r.get("ids") or [], caller)
                    r["replaced_chunks"] = killed
                    audit(caller, "ingest_by_ref", f"{r['path']} chunks={r['chunks']} replaced={killed}")
                    return self._send(200, {**r, "source": "blob"})
                if d.get("content"):
                    # 远程平台入口：直接给文本，不要求文件在服务端本机
                    with LOCK:
                        r = p.ingest_text(str(d["content"]), str(d.get("name") or "inline"))
                        killed = replace_chunks(str(d.get("name") or ""), r.get("ids") or [], caller)
                    r["replaced_chunks"] = killed
                    audit(caller, "ingest_text", f"{r['path']} chunks={r['chunks']} replaced={killed}")
                    return self._send(200, r)
                loc = d.get("path")
                if not loc:
                    return self._send(400, {"error": "需要 content（文本）或 path（服务端本机文件）"})
                with LOCK:
                    r = p.ingest(loc)
                    killed = replace_chunks(str(r.get("path") or ""), r.get("ids") or [], caller)
                r["replaced_chunks"] = killed
                audit(caller, "ingest", f"{r['path']} chunks={r['chunks']} replaced={killed}")
                return self._send(200, r)
            if path == "/recall":
                q = (d.get("query") or "").strip()
                if not q:
                    return self._send(400, {"error": "query 必填"})
                hits = p.recall(q, k=int(d.get("k") or 5))
                audit(caller, "recall", f"q={q[:40]} n={len(hits)}")
                return self._send(200, {"results": [
                    {"id": h.entry_id, "text": h.text, "score": h.score, "provenance": h.provenance}
                    for h in hits]})
            if path == "/render":
                q = (d.get("query") or "").strip()
                hits = p.recall(q, k=int(d.get("k") or 8))
                out = p.render(hits, int(d.get("budget_tokens") or 4096))
                audit(caller, "render", f"q={q[:40]} tokens={out['injected_tokens']}")
                return self._send(200, out)
            if path == "/distill":
                text = (d.get("text") or "").strip()
                if len(text) < 20:
                    return self._send(400, {"error": "text 太短"})
                facts = DISTILLER.distill(text)
                ids = []
                if d.get("write"):
                    for f in facts:
                        with LOCK:
                            from tools.cog.ports import Chunk
                            ids.append(p.store.upsert(
                                Chunk(chunk_id=f"fact:{hash(f.text) & 0xFFFFFFFF:08x}", doc_id="distill",
                                      text=f.text, start_line=0, end_line=0, section_path="facts"),
                                scope=scope, meta={"source_kind": "distill", "evidence": f.evidence},
                                tags=["fact"]))
                audit(caller, "distill", f"facts={len(facts)} written={len(ids)}")
                return self._send(200, {"facts": [f.__dict__ for f in facts], "written": len(ids)})
            if path == "/tombstone":
                mid = d.get("id")
                if not mid:
                    return self._send(400, {"error": "id 必填"})
                with LOCK:
                    p.store.tombstone(mid, d.get("reason") or "")
                audit(caller, "tombstone", f"id={mid}")
                return self._send(200, {"ok": True, "state": "tombstone"})
            return self._send(404, {"error": "not found"})
        except FileNotFoundError as e:
            return self._send(400, {"error": f"文件不存在: {e}"})
        except Exception as e:
            return self._send(500, {"error": str(e)[:200]})


def main() -> None:
    ap = _UP()
    ap.add_argument("--port", type=int, default=8768)
    a = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), H)
    print(f"cog-api on http://127.0.0.1:{a.port}")
    srv.serve_forever()


if __name__ == "__main__":
    main()
