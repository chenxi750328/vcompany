#!/usr/bin/env python3
"""L5 AG-MEM · 向量索引库（Ollama embed + sqlite；按 memberId 分库）。"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

VC = Path("/home/cx/vcompany")
REGISTRY = VC / "data/ag-memory-consolidate-registry.json"
CAPABILITIES = VC / "data/runtime-capabilities.json"

DEFAULT_EMBED = {
    "provider": "ollama",
    "model": "nomic-embed-text",
    "url": "http://127.0.0.1:11434/api/embeddings",
    "dims": 768,
}


def _now() -> str:
    return datetime.now().astimezone().isoformat()


def load_registry() -> dict:
    if REGISTRY.is_file():
        try:
            return json.loads(REGISTRY.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {}


def embed_config() -> dict:
    cfg = DEFAULT_EMBED.copy()
    if CAPABILITIES.is_file():
        try:
            cap = json.loads(CAPABILITIES.read_text(encoding="utf-8"))
            sem = (cap.get("memory") or {}).get("semanticSearch") or {}
            emb = sem.get("embed") or {}
            cfg.update({k: v for k, v in emb.items() if v is not None})
        except json.JSONDecodeError:
            pass
    return cfg


def member_paths(member_id: str) -> dict[str, Path]:
    reg = load_registry()
    prof = (reg.get("members") or {}).get(member_id) or {}
    slug = member_id.removeprefix("ag-")
    memory_dir = prof.get("memoryDir")
    if memory_dir:
        md = Path(memory_dir) if str(memory_dir).startswith("/") else VC / memory_dir
    else:
        md = VC / "data" / slug / "memory"
    idx = prof.get("vectorIndexPath")
    if idx:
        ip = Path(idx) if str(idx).startswith("/") else VC / idx
    else:
        ip = VC / "data" / slug / ".vector" / "index.sqlite"
    return {"memoryDir": md, "vectorIndexPath": ip}


def narrative_sources(member_id: str) -> list[Path]:
    paths = member_paths(member_id)
    md = paths["memoryDir"]
    files: list[Path] = []
    if md.is_dir():
        for pat in ("**/*.md", "**/*.jsonl"):
            files.extend(sorted(md.glob(pat)))
    prof = (load_registry().get("members") or {}).get(member_id) or {}
    recent = prof.get("recentMemory")
    if recent:
        p = Path(recent)
        if p.is_file() and p not in files:
            files.append(p)
    return files


def _chunk_text(text: str, *, max_chars: int = 900) -> list[str]:
    text = text.strip()
    if not text:
        return []
    parts: list[str] = []
    for block in re.split(r"\n## ", text):
        block = block.strip()
        if not block:
            continue
        if not block.startswith("#"):
            block = "## " + block
        while len(block) > max_chars:
            parts.append(block[:max_chars])
            block = block[max_chars:]
        if block:
            parts.append(block)
    return parts or [text[:max_chars]]


def ollama_embed(text: str, cfg: dict | None = None) -> list[float]:
    cfg = cfg or embed_config()
    body = json.dumps({"model": cfg["model"], "prompt": text[:4000]}).encode("utf-8")
    req = urllib.request.Request(
        cfg.get("url") or DEFAULT_EMBED["url"],
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    vec = data.get("embedding")
    if not isinstance(vec, list) or not vec:
        raise RuntimeError(f"ollama embed empty: {data}")
    return [float(x) for x in vec]


def _cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS chunks (
            id TEXT PRIMARY KEY,
            source TEXT NOT NULL,
            title TEXT,
            text TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            embedding TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
        """
    )
    return conn


def index_member(member_id: str, *, dry_run: bool = False) -> dict:
    cfg = embed_config()
    paths = member_paths(member_id)
    sources = narrative_sources(member_id)
    if not sources:
        return {"ok": True, "memberId": member_id, "indexed": 0, "note": "no_sources"}

    if dry_run:
        return {"ok": True, "memberId": member_id, "dryRun": True, "sources": [str(p) for p in sources]}

    conn = _connect(paths["vectorIndexPath"])
    indexed = 0
    for fp in sources:
        try:
            text = fp.read_text(encoding="utf-8")
        except OSError:
            continue
        rel = str(fp)
        for i, chunk in enumerate(_chunk_text(text)):
            chash = hashlib.sha256(chunk.encode("utf-8")).hexdigest()[:16]
            cid = hashlib.sha256(f"{rel}:{i}:{chash}".encode()).hexdigest()[:24]
            row = conn.execute("SELECT content_hash FROM chunks WHERE id=?", (cid,)).fetchone()
            if row and row[0] == chash:
                continue
            vec = ollama_embed(chunk, cfg)
            conn.execute(
                "INSERT OR REPLACE INTO chunks(id,source,title,text,content_hash,embedding,updated_at) VALUES (?,?,?,?,?,?,?)",
                (cid, rel, fp.name, chunk, chash, json.dumps(vec), _now()),
            )
            indexed += 1
    conn.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES (?,?)",
        ("embed_model", cfg["model"]),
    )
    conn.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES (?,?)",
        ("updated_at", _now()),
    )
    conn.commit()
    conn.close()
    return {
        "ok": True,
        "memberId": member_id,
        "indexed": indexed,
        "indexPath": str(paths["vectorIndexPath"]),
        "embedModel": cfg["model"],
        "sources": len(sources),
    }


def search_member(member_id: str, query: str, *, top_k: int = 5) -> dict:
    query = (query or "").strip()
    if not query:
        return {"ok": False, "error": "empty_query"}
    cfg = embed_config()
    paths = member_paths(member_id)
    if not paths["vectorIndexPath"].is_file():
        return {"ok": True, "memberId": member_id, "hits": [], "note": "index_missing"}

    qvec = ollama_embed(query, cfg)
    conn = _connect(paths["vectorIndexPath"])
    rows = conn.execute("SELECT id, source, title, text, embedding FROM chunks").fetchall()
    conn.close()
    scored: list[dict[str, Any]] = []
    for cid, source, title, text, emb_json in rows:
        try:
            vec = json.loads(emb_json)
        except json.JSONDecodeError:
            continue
        score = _cosine(qvec, vec)
        if score <= 0.05:
            continue
        scored.append(
            {
                "id": cid,
                "source": source,
                "title": title,
                "text": text[:800],
                "score": round(score, 4),
            }
        )
    scored.sort(key=lambda r: -r["score"])
    return {"ok": True, "memberId": member_id, "query": query[:200], "hits": scored[:top_k]}
