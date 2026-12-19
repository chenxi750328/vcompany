#!/usr/bin/env python3
"""MCP 记忆服务（stdio）—— 平台无关。

设计要点（总裁 2026-11-03）：
  **服务端不需要知道有哪些 Agent 平台**。它只做两件事：
    1) 说清"我能提供什么"（tools/list + 参数契约）
    2) 按调用方给的 ag_id 读写（身份由客户端声明，服务端只校验存在性）
  平台清单、实例绑定、注入方式，全部是客户端自己的事。

用法（各平台在各自的 MCP 配置里启动它）：
    python3 /home/cx/dptest/tools/mcp/memory_server.py --ag chenxiaojiu
    python3 /home/cx/dptest/tools/mcp/memory_server.py            # 身份由每次调用传
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

MEM0 = os.environ.get("MEM0_API", "http://127.0.0.1:8766")
COG = os.environ.get("COG_API", "http://127.0.0.1:8768")
DEFAULT_AG = None
PROTOCOL = "2025-06-18"


def http(path: str, payload: dict | None = None, base: str = MEM0, ag: str = "mcp", timeout: int = 120) -> dict:
    url = base.rstrip("/") + path
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data,
                                 headers={"content-type": "application/json", "x-ag-id": ag})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode() or "{}")


TOOLS = [
    {
        "name": "mem_search",
        "description": "搜索记忆与文件索引（混合检索：关键词+语义）。evidence=true 时返回来源文件与行号。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "自然语言问题或关键词"},
                "scope": {"type": "string", "enum": ["shared", "seat", "private", "all"], "description": "默认 all"},
                "limit": {"type": "integer", "description": "返回条数，默认 5，最大 20"},
                "evidence": {"type": "boolean", "description": "true=带溯源（path:行号），走可回原文的索引"},
                "ag_id": {"type": "string", "description": "身份（缺省用启动参数 --ag）"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "mem_get",
        "description": "按 id 取一条记忆的完整内容与元数据（search 只回摘要时用这个看全文）。",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string", "required": True}, "ag_id": {"type": "string"}},
            "required": ["id"],
        },
    },
    {
        "name": "mem_update",
        "description": "按 id 修改一条记忆的内容（旧值进变更历史，不丢）。只改一条，不是新建。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "记忆 id"},
                "text": {"type": "string", "description": "新的内容"},
                "metadata": {"type": "object", "description": "要合并的元数据（可选）"},
                "ag_id": {"type": "string"},
            },
            "required": ["id"],
        },
    },
    {
        "name": "mem_create",
        "description": "新建一条记忆（一句自包含的事实/结论）。scope=shared 全公司；seat 同席位分身共享；private 仅本分身。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "一句话事实，<200 字，不要写临时进度"},
                "scope": {"type": "string", "enum": ["shared", "seat", "private"], "description": "默认 seat"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "pinned": {"type": "boolean", "description": "置顶（总裁纠正类）"},
                "ag_id": {"type": "string"},
            },
            "required": ["text"],
        },
    },
    {
        "name": "mem_forget",
        "description": "把一条记忆标记为失效（软删，不物理删除，历史可查）。",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string"}, "reason": {"type": "string"}, "ag_id": {"type": "string"}},
            "required": ["id"],
        },
    },
    {
        "name": "mem_list",
        "description": "列出本席最近的记忆条目（共享 + 本席 + 本分身），不需要给查询词。开工时先调这个恢复上下文。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "description": "返回条数，默认 15"},
                "ag_id": {"type": "string", "description": "身份（缺省用启动参数 --ag）"},
            },
        },
    },
    {
        "name": "mem_append",
        "description": "往本席记忆流追加一条记录（进度/决定/卡点），不需要先检索；要新建独立条目请用 mem_create。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "记录内容（一句或几句）"},
                "kind": {"type": "string", "enum": ["state", "log"], "description": "state=当前状态（可覆盖），log=流水（只追加），默认 log"},
                "ag_id": {"type": "string"},
            },
            "required": ["text"],
        },
    },
    {
        "name": "file_read",
        "description": "读文件内容（文本返回 text，二进制返回 base64），含版本号。",
        "inputSchema": {
            "type": "object",
            "properties": {"key": {"type": "string", "description": "逻辑键（读最新版本）"},
                           "id": {"type": "string", "description": "文件 id"},
                           "ag_id": {"type": "string"}},
        },
    },
    {
        "name": "file_write",
        "description": "按 key 改写文件内容（原地编辑，自动版本+1）。可带 base_version 做乐观锁：版本不符返回冲突。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "key": {"type": "string", "description": "逻辑键（文件身份）"},
                "content": {"type": "string", "description": "新文本内容"},
                "content_base64": {"type": "string", "description": "新内容（二进制）"},
                "content_type": {"type": "string"},
                "base_version": {"type": "integer", "description": "基于哪个版本改（冲突检测）"},
                "ag_id": {"type": "string"},
            },
            "required": ["key"],
        },
    },
    {
        "name": "file_patch",
        "description": "局部修改，不用整份重写：append 追加；old/new 替换子串；start_line/end_line 替换行区间。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "key": {"type": "string", "description": "逻辑键"},
                "append": {"type": "string", "description": "在末尾追加的内容"},
                "old": {"type": "string", "description": "要被替换的片段"},
                "new": {"type": "string", "description": "替换成什么"},
                "start_line": {"type": "integer", "description": "替换起始行（1-based）"},
                "end_line": {"type": "integer", "description": "替换结束行（含）"},
                "content": {"type": "string", "description": "替换进去的文本"},
                "ag_id": {"type": "string"},
            },
            "required": ["key"],
        },
    },
    {
        "name": "file_put",
        "description": "存一个文件（任意类型：文档/图片/压缩包）。按内容哈希去重，返回 id 与 hash，可带逻辑键（如 daily/2026-11-04、kb/xxx）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "本地文件路径（与 content_base64 二选一）"},
                "content_base64": {"type": "string", "description": "文件内容（base64）"},
                "content_type": {"type": "string", "description": "MIME 类型；不给则按扩展名推断"},
                "key": {"type": "string", "description": "逻辑键（应用自定义，可用于 file_list 前缀检索）"},
                "scope": {"type": "string", "enum": ["company", "seat", "self"], "description": "默认 seat"},
                "ag_id": {"type": "string", "description": "身份（缺省用启动参数 --ag）"},
            },
        },
    },
    {
        "name": "file_get",
        "description": "取回文件原始内容（base64 + MIME + 大小），按 id 或 hash。",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string"}, "hash": {"type": "string"},
                           "key": {"type": "string", "description": "逻辑键（取该键的最新版本）"},
                           "ag_id": {"type": "string"}},
        },
    },
    {
        "name": "file_list",
        "description": "列出已存文件（按逻辑键前缀过滤，如 daily/、kb/），不含已失效的。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prefix": {"type": "string", "description": "逻辑键前缀"},
                "scope": {"type": "string", "enum": ["company", "seat", "self"]},
                "limit": {"type": "integer", "description": "默认 30"},
                "ag_id": {"type": "string"},
            },
        },
    },
    {
        "name": "file_forget",
        "description": "把一个文件标记为失效（软删，不物理删除；列表默认不再显示，字节仍在）。",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string"}, "reason": {"type": "string"}, "ag_id": {"type": "string"}},
            "required": ["id"],
        },
    },
    {
        "name": "file_ingest",
        "description": "把文本切片入库（mem0 检索可命中，带来源与行号）。远程调用方用 content 直接送文本；path 仅当文件就在服务端本机时可用。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "content": {"type": "string", "description": "文本内容（首次上传用）"},
                "id": {"type": "string", "description": "已存文件 id（复用，不用再传内容）"},
                "hash": {"type": "string", "description": "已存文件内容哈希（复用）"},
                "name": {"type": "string", "description": "来源名（配合 content 使用，如 notes/xxx.md）"},
                "path": {"type": "string", "description": "服务端本机文件路径（仅本机工具/脚本用）"},
                "scope": {"type": "string", "enum": ["seat", "company"], "description": "默认 seat"},
                "ag_id": {"type": "string"},
            },
        },
    },
]


def resolve_ag(args: dict) -> str:
    ag = str(args.get("ag_id") or DEFAULT_AG or "").strip()
    if not ag:
        raise ValueError("缺少身份：请在调用里给 ag_id，或启动时加 --ag <编制 id>")
    return ag


def call_tool(name: str, args: dict) -> dict:
    ag = resolve_ag(args)
    if name == "mem_search":
        q = str(args.get("query") or "")
        if args.get("evidence"):
            r = http("/recall", {"query": q, "k": int(args.get("limit") or 5)}, base=COG, ag=ag)
            rows = []
            for x in r.get("results") or []:
                p = x.get("provenance") or {}
                ref = f"{p.get('path')}:{p.get('start_line')}-{p.get('end_line')}" if p.get("path") else "无来源"
                rows.append(f"- {str(x.get('text'))[:200]}  〔{ref}〕")
            return {"content": [{"type": "text", "text": "\n".join(rows) or "（未命中）"}]}
        scope = str(args.get("scope") or "all")
        body = {"query": q, "scope": scope, "limit": min(int(args.get("limit") or 5), 20)}
        if scope != "shared":
            body["user_id"] = ag
        r = http("/search", body, ag=ag)
        rows = [f"- {x.get('memory')}  (score {x.get('score')})" for x in (r.get("results") or [])]
        return {"content": [{"type": "text", "text": "\n".join(rows) or "（未命中）"}]}
    if name == "mem_get":
        r = http("/mem/get", {"id": str(args.get("id") or "")}, ag=ag)
        return {"content": [{"type": "text", "text": f"{r.get('memory')}\n---\nuser_id={r.get('user_id')} updated_at={r.get('updated_at')}"}]}
    if name == "mem_update":
        body = {"id": str(args.get("id") or "")}
        if args.get("text") is not None:
            body["text"] = args["text"]
        if args.get("metadata"):
            body["metadata"] = args["metadata"]
        r = http("/mem/update", body, ag=ag, timeout=120)
        return {"content": [{"type": "text", "text": f"已更新 {r.get('id')}" if r.get("ok") else f"失败: {r}"}]}
    if name == "mem_create":
        r = http("/add", {"text": str(args.get("text") or ""),
                          "scope": str(args.get("scope") or "seat"),
                          "tags": args.get("tags") or [],
                          "pinned": bool(args.get("pinned")),
                          "user_id": ag}, ag=ag)
        return {"content": [{"type": "text", "text": "已写入" if r.get("ok") else f"写入失败: {r}"}]}
    if name == "mem_forget":
        r = http("/tombstone", {"id": str(args.get("id") or ""), "reason": str(args.get("reason") or "")}, ag=ag)
        return {"content": [{"type": "text", "text": f"已标记失效（软删）: {r.get('id')}" if r.get("ok") else f"失败: {r}"}]}
    if name == "mem_list":
        seat = ag.split("-")[0]
        uids = ["vcompany", f"seat:{seat}", ag]
        r = http(f"/recent?uids={','.join(uids)}&limit={int(args.get('limit') or 15)}"
                 f"&exclude_tags=task,record", ag=ag)
        items = r.get("items") or []
        lines = [f"- [{str(x.get('created_at'))[:16]}] {str(x.get('memory'))[:160]}" for x in items]
        head = f"本席记忆（shared+seat+private，共 {len(items)} 条，最近优先）："
        return {"content": [{"type": "text", "text": head + "\n" + ("\n".join(lines) if lines else "（空）")}]}
    if name == "mem_append":
        kind = str(args.get("kind") or "log")
        r = http("/add", {"text": str(args.get("text") or ""), "scope": "seat",
                          "tags": [kind], "pinned": False, "user_id": ag,
                          "metadata": {"kind": kind}}, ag=ag)
        return {"content": [{"type": "text", "text": f"已记录（{kind}）" if r.get("ok") else f"写入失败: {r}"}]}
    if name == "file_read":
        q = "/file/read?" + ("key=" + str(args["key"]) if args.get("key") else "id=" + str(args.get("id") or ""))
        r = http(q, None, ag=ag)
        if r.get("text") is not None:
            return {"content": [{"type": "text", "text": f"v{r.get('version')}｜{r.get('content_type')}\n{r.get('text')}"}]}
        return {"content": [{"type": "text", "text": f"v{r.get('version')}｜{r.get('content_type')}｜base64 {len(r.get('base64') or '')} 字符"}]}
    if name == "file_write":
        body = {"key": str(args.get("key") or ""), "base_version": args.get("base_version")}
        if args.get("content_base64"):
            body["content_base64"] = args["content_base64"]
        elif args.get("content") is not None:
            body["content"] = args["content"]
        if args.get("content_type"):
            body["content_type"] = args["content_type"]
        r = http("/file/write", body, ag=ag, timeout=180)
        return {"content": [{"type": "text", "text": f"已写：{r.get('key')}｜v{r.get('version')}"}]}
    if name == "file_patch":
        body = {"key": str(args.get("key") or "")}
        for k in ("append", "old", "new", "start_line", "end_line", "content"):
            if args.get(k) is not None:
                body[k] = args[k]
        r = http("/file/patch", body, ag=ag, timeout=180)
        return {"content": [{"type": "text", "text": f"已改：{r.get('key')}｜v{r.get('version')}"}]}
    if name == "file_put":
        body = {"scope": str(args.get("scope") or "seat"),
                "key": str(args.get("key") or ""),
                "metadata": args.get("metadata") or {}}
        if args.get("content_base64"):
            body["content_base64"] = args["content_base64"]
        elif args.get("path"):
            body["path"] = args["path"]
        else:
            raise ValueError("需要 path 或 content_base64")
        if args.get("content_type"):
            body["content_type"] = args["content_type"]
        r = http("/file/put", body, ag=ag, timeout=180)
        return {"content": [{"type": "text",
                             "text": f"已存：{r.get('key') or r.get('id')}｜v{r.get('version')}｜{r.get('size')}B｜{r.get('content_type')}"
                                     + ("｜未变化" if r.get("unchanged") else (f"｜替换 v{int(r.get('version') or 1)-1}" if r.get("supersedes") else ""))}]}
    if name == "file_get":
        r = http("/file/get", {"id": args.get("id") or "", "hash": args.get("hash") or "",
                               "key": args.get("key") or ""}, ag=ag, timeout=180)
        return {"content": [{"type": "text",
                             "text": json.dumps({k: r.get(k) for k in ("id", "key", "content_type", "size", "hash", "state")}, ensure_ascii=False)}]}
    if name == "file_list":
        q = f"/file/list?limit={int(args.get('limit') or 30)}"
        if args.get("prefix"):
            q += "&prefix=" + str(args["prefix"])
        if args.get("scope"):
            q += "&scope=" + str(args["scope"])
        r = http(q, None, ag=ag)
        rows = [f"- {x.get('key') or x.get('id')}｜{x.get('size')}B｜{x.get('content_type')}｜{str(x.get('created_at'))[:16]}"
                for x in (r.get("items") or [])]
        return {"content": [{"type": "text", "text": "\n".join(rows) or "（空）"}]}
    if name == "file_forget":
        r = http("/file/forget", {"id": str(args.get("id") or ""), "reason": str(args.get("reason") or "")}, ag=ag)
        return {"content": [{"type": "text", "text": f"已标记失效: {r.get('id')}" if r.get("ok") else f"失败: {r}"}]}
    if name == "file_ingest":
        if args.get("id") or args.get("hash"):
            body = {"id": args.get("id") or "", "hash": args.get("hash") or "",
                    "scope": str(args.get("scope") or "seat")}
        elif args.get("content"):
            body = {"content": str(args["content"]), "name": str(args.get("name") or "inline"),
                    "scope": str(args.get("scope") or "seat")}
        elif args.get("path"):
            body = {"path": str(args["path"]), "scope": str(args.get("scope") or "seat")}
        else:
            raise ValueError("需要 content（文本）或 path（服务端本机文件）")
        r = http("/ingest", body, base=COG, ag=ag, timeout=300)
        return {"content": [{"type": "text",
                             "text": f"已入库：{r.get('path')}｜切片 {r.get('chunks')} 片｜写入 {r.get('written')} 条"}]}
    raise ValueError(f"未知工具 {name}")


def send(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> None:
    global DEFAULT_AG
    for i, a in enumerate(sys.argv):
        if a == "--ag" and i + 1 < len(sys.argv):
            DEFAULT_AG = sys.argv[i + 1]
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            continue
        mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
        try:
            if method == "initialize":
                send({"jsonrpc": "2.0", "id": mid, "result": {
                    "protocolVersion": PROTOCOL,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "vcompany-memory", "version": "0.1.0"},
                }})
            elif method == "notifications/initialized":
                continue
            elif method == "tools/list":
                send({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}})
            elif method == "tools/call":
                name = params.get("name")
                try:
                    send({"jsonrpc": "2.0", "id": mid, "result": call_tool(name, params.get("arguments") or {})})
                except Exception as e:
                    send({"jsonrpc": "2.0", "id": mid,
                          "result": {"content": [{"type": "text", "text": f"错误: {e}"}], "isError": True}})
            elif method in ("ping",):
                send({"jsonrpc": "2.0", "id": mid, "result": {}})
            elif mid is not None:
                send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"unknown method {method}"}})
        except Exception as e:
            if mid is not None:
                send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": str(e)[:200]}})


if __name__ == "__main__":
    main()
