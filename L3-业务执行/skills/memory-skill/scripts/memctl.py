#!/usr/bin/env python3
"""memctl — 记忆层命令行客户端（平台无关，只走 HTTP）

用法：
  memctl.py list   [--limit 15] [--scope all|company|seat|self]
  memctl.py create --text "…" [--scope seat|company|self] [--tags a,b] [--pinned]
  memctl.py append --text "…" [--kind log|state]
  memctl.py search --query "…" [--scope all] [--limit 5] [--evidence]
  memctl.py forget --id <id> [--reason "…"]
  memctl.py ingest --path <file> [--scope seat|company]

身份：--ag <编制id>（必需）  --clone <分身id>（可选）
环境变量：MEM0_API（默认 http://127.0.0.1:8766）、COG_API（默认 http://127.0.0.1:8768）
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

MEM0 = os.environ.get("MEM0_API", "http://127.0.0.1:8766").rstrip("/")
COG = os.environ.get("COG_API", "http://127.0.0.1:8768").rstrip("/")


def call(base: str, path: str, payload: dict | None, ag: str, timeout: int = 120) -> dict:
    url = base + path
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data,
                                 headers={"content-type": "application/json", "x-ag-id": ag})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:300]
        raise SystemExit(f"[HTTP {e.code}] {body}")
    except urllib.error.URLError as e:
        raise SystemExit(f"[连接失败] {base} {e}")


def main() -> int:
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("cmd", choices=["list", "create", "append", "search", "forget", "ingest",
                                    "file-put", "file-get", "file-list", "file-forget",
                                    "file-read", "file-write", "file-patch", "health"])
    ap.add_argument("--ag", default=os.environ.get("MEM_AG", ""), help="编制 id（必需）")
    ap.add_argument("--clone", default=os.environ.get("MEM_CLONE", ""), help="分身 id（可选）")
    ap.add_argument("--text")
    ap.add_argument("--query")
    ap.add_argument("--path")
    ap.add_argument("--content", default="")
    ap.add_argument("--name", default="inline")
    ap.add_argument("--id")
    ap.add_argument("--reason", default="")
    ap.add_argument("--tags", default="")
    ap.add_argument("--kind", default="log")
    ap.add_argument("--scope", default="")
    ap.add_argument("--limit", type=int, default=5)
    ap.add_argument("--evidence", action="store_true")
    ap.add_argument("--pinned", action="store_true")
    ap.add_argument("--key", default="")
    ap.add_argument("--prefix", default="")
    ap.add_argument("--content-type", default="")
    ap.add_argument("--hash", default="")
    ap.add_argument("--append", default="")
    ap.add_argument("--old", default="")
    ap.add_argument("--new", default="")
    ap.add_argument("--start-line", type=int, default=0)
    ap.add_argument("--end-line", type=int, default=0)
    ap.add_argument("--base-version", type=int, default=0)
    a = ap.parse_args()

    if a.cmd == "health":
        print(json.dumps({"mem0": call(MEM0, "/health", None, "memctl") if True else {}, }, ensure_ascii=False))
        return 0
    if not a.ag:
        raise SystemExit("缺少身份：--ag <编制id> 或设置 MEM_AG")
    principal = f"{a.ag}/{a.clone}" if a.clone else a.ag
    tags = [t for t in (a.tags.split(",") if a.tags else []) if t]

    if a.cmd == "list":
        scope = a.scope or "all"
        seat = a.ag
        uids = {"company": ["vcompany"],
                "seat": [f"seat:{seat}"],
                "self": [principal if a.clone else seat],
                "all": ["vcompany", f"seat:{seat}"] + ([principal] if a.clone else [seat])}[scope]
        q = ",".join(urllib.parse.quote(u) for u in dict.fromkeys(uids))
        r = call(MEM0, f"/recent?uids={q}&limit={a.limit}&exclude_tags=task,record", None, principal)
        items = r.get("items") or []
        for x in items:
            print(f"- [{str(x.get('created_at'))[:16]}] {str(x.get('memory'))[:160]}")
        print(f"（共 {len(items)} 条，scope={scope}）")
        return 0

    if a.cmd == "create":
        if not a.text:
            raise SystemExit("create 需要 --text")
        payload = {"text": a.text, "scope": a.scope or "seat", "tags": tags,
                   "pinned": a.pinned, "user_id": principal}
        r = call(MEM0, "/add", payload, principal)
        print("已写入" if r.get("ok") else f"失败: {r}")
        return 0

    if a.cmd == "append":
        if not a.text:
            raise SystemExit("append 需要 --text")
        r = call(MEM0, "/add", {"text": a.text, "scope": "seat", "tags": [a.kind],
                                "user_id": principal, "metadata": {"kind": a.kind}}, principal)
        print(f"已记录（{a.kind}）" if r.get("ok") else f"失败: {r}")
        return 0

    if a.cmd == "search":
        if not a.query:
            raise SystemExit("search 需要 --query")
        if a.evidence:
            r = call(COG, "/recall", {"query": a.query, "k": a.limit}, principal)
            for x in r.get("results") or []:
                p = x.get("provenance") or {}
                ref = f"{p.get('path')}:{p.get('start_line')}-{p.get('end_line')}" if p.get("path") else "无来源"
                print(f"- {str(x.get('text'))[:200]}  〔{ref}〕")
            return 0
        r = call(MEM0, "/search", {"query": a.query, "scope": a.scope or "all",
                                   "limit": a.limit, "user_id": principal}, principal)
        for x in r.get("results") or []:
            print(f"- {str(x.get('memory'))[:200]}  (score {x.get('score')})")
        return 0

    if a.cmd == "forget":
        if not a.id:
            raise SystemExit("forget 需要 --id")
        r = call(MEM0, "/tombstone", {"id": a.id, "reason": a.reason}, principal)
        print(f"已标记失效: {r.get('id')}" if r.get("ok") else f"失败: {r}")
        return 0

    if a.cmd == "file-put":
        if not a.path:
            raise SystemExit("file-put 需要 --path")
        body = {"path": a.path, "scope": a.scope or "seat", "key": a.key}
        if a.content_type:
            body["content_type"] = a.content_type
        r = call(MEM0, "/file/put", body, principal, timeout=300)
        print(f"已存：{r.get('key') or r.get('id')}｜{r.get('size')}B｜{r.get('content_type')}｜去重={r.get('deduped')}")
        return 0
    if a.cmd == "file-get":
        r = call(MEM0, f"/file/get?id={urllib.parse.quote(a.id or '')}&hash={urllib.parse.quote(a.hash or '')}", None, principal, timeout=300)
        print(json.dumps({k: r.get(k) for k in ("id", "key", "content_type", "size", "hash", "state")}, ensure_ascii=False))
        return 0
    if a.cmd == "file-list":
        q = f"/file/list?limit={a.limit}"
        if a.prefix:
            q += "&prefix=" + urllib.parse.quote(a.prefix)
        if a.scope:
            q += "&scope=" + urllib.parse.quote(a.scope)
        r = call(MEM0, q, None, principal)
        for x in r.get("items") or []:
            print(f"- {x.get('key') or x.get('id')}｜{x.get('size')}B｜{x.get('content_type')}｜{str(x.get('created_at'))[:16]}")
        return 0
    if a.cmd == "file-read":
        if not a.key and not a.id:
            raise SystemExit("file-read 需要 --key 或 --id")
        q = f"/file/read?key={urllib.parse.quote(a.key)}" if a.key else f"/file/read?id={urllib.parse.quote(a.id)}"
        r = call(MEM0, q, None, principal)
        print(f"v{r.get('version')}｜{r.get('content_type')}")
        print(r.get("text") if r.get("text") is not None else f"<base64 {len(r.get('base64') or '')} 字符>")
        return 0
    if a.cmd == "file-write":
        if not a.key or a.content == "":
            raise SystemExit("file-write 需要 --key 和 --content")
        body = {"key": a.key, "content": a.content}
        if a.base_version:
            body["base_version"] = a.base_version
        r = call(MEM0, "/file/write", body, principal, timeout=300)
        print(f"已写：{r.get('key')}｜v{r.get('version')}")
        return 0
    if a.cmd == "file-patch":
        if not a.key:
            raise SystemExit("file-patch 需要 --key")
        body = {"key": a.key}
        if a.append:
            body["append"] = a.append.replace("\\n", "\n")
        if a.old:
            body["old"] = a.old
            body["new"] = a.new
        if a.start_line:
            body["start_line"] = a.start_line
            body["end_line"] = a.end_line or a.start_line
            body["content"] = a.content
        r = call(MEM0, "/file/patch", body, principal, timeout=300)
        print(f"已改：{r.get('key')}｜v{r.get('version')}")
        return 0
    if a.cmd == "file-forget":
        if not a.id:
            raise SystemExit("file-forget 需要 --id")
        r = call(MEM0, "/file/forget", {"id": a.id, "reason": a.reason}, principal)
        print(f"已标记失效: {r.get('id')}" if r.get("ok") else f"失败: {r}")
        return 0
    if a.cmd == "ingest":
        if a.id or a.hash:
            body = {"id": a.id or "", "hash": a.hash or "", "scope": a.scope or "seat"}
        elif a.content:
            body = {"content": a.content, "name": a.name, "scope": a.scope or "seat"}
        elif a.path:
            body = {"path": a.path, "scope": a.scope or "seat"}
        else:
            raise SystemExit("ingest 需要 --content（文本）或 --path（服务端本机文件）")
        r = call(COG, "/ingest", body, principal, timeout=300)
        print(f"已入库：{r.get('path')}｜切片 {r.get('chunks')} 片｜写入 {r.get('written')} 条")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
