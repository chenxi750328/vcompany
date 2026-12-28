"""Index + Retriever 适配器：走已上线的 mem0 服务（:8766）。

这一层让 COG 主干不直接依赖 mem0 —— 换 qdrant/pgvector/sqlite 只需换本文件，
主干与切片/注入逻辑不动。provenance（path/行号/hash/source_kind）走 metadata 透传。
"""
from __future__ import annotations

import json
import urllib.request

from ..ports import Chunk, Hit

API = "http://127.0.0.1:8766"


class Mem0Store:
    def __init__(self, base_url: str = API, ag_id: str = "cog"):
        self.base = base_url.rstrip("/")
        self.ag = ag_id

    # ---- Index 端口 ----
    def upsert(self, chunk: Chunk, scope: str = "shared", meta: dict | None = None,
               tags: list[str] | None = None) -> str:
        body = {
            "text": chunk.text,
            "scope": scope,
            "tags": tags or ["doc"],
            "metadata": {
                "path": (meta or {}).get("path", ""),
                "start_line": chunk.start_line,
                "end_line": chunk.end_line,
                "section": chunk.section_path,
                "hash": chunk.chunk_id,
                "source_kind": (meta or {}).get("source_kind", ""),
                "doc_id": chunk.doc_id,
                **(meta or {}),
            },
        }
        r = self._post("/add", body)
        res = (r.get("result") or {}).get("results") or []
        return str(res[0].get("id")) if res else ""

    def tombstone(self, entry_id: str, reason: str = "") -> None:
        """软删：打 state=tombstone，不物理删除（COG R-COG-09）。"""
        self._post("/tombstone", {"id": entry_id, "reason": reason})

    # ---- Retriever 端口 ----
    def query(self, q: str, k: int = 5, scope: str = "all", user_id: str | None = None) -> list[Hit]:
        body = {"query": q, "scope": scope, "limit": k}
        if user_id:
            body["user_id"] = user_id
        r = self._post("/search", body)
        out = []
        for it in r.get("results") or []:
            md = it.get("metadata") or {}
            out.append(Hit(
                entry_id=str(it.get("id")), text=it.get("memory") or "",
                score=float(it.get("score") or 0), channel=scope,
                provenance={kk: md.get(kk) for kk in
                            ("path", "start_line", "end_line", "section", "hash", "source_kind") if md.get(kk) is not None},
            ))
        return out

    def _post(self, path: str, payload: dict) -> dict:
        req = urllib.request.Request(self.base + path, data=json.dumps(payload).encode(),
                                     headers={"content-type": "application/json", "x-ag-id": self.ag})
        with urllib.request.urlopen(req, timeout=120) as resp:
            return json.loads(resp.read().decode())
