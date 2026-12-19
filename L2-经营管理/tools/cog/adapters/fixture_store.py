"""Index + Retriever 适配器（测试替身）：纯内存，无网络，可注入时延/故障。

用途：让契约测试可重复、不依赖活服务（mem0 :8766）。
与 Mem0Store 同 API（upsert / tombstone / query），主干无需感知。

控制项：
  FixtureStore.reset()          清空（测试间隔离）
  store.latency_ms = 3          每次 query 注入固定时延（T5 用）
  store.fail_mode = True        query 返回 [] + last_error（结构化降级，不抛异常，T6 用）
"""
from __future__ import annotations

import hashlib
import re
import time

from ..ports import Chunk, Hit

# 进程内共享池：同一测试进程内的多个 pipeline 看到同一份数据（T7 分身同步需要）
_POOL: dict[str, dict] = {}
_TOKEN = re.compile(r"[\u4e00-\u9fff]{1,2}|[A-Za-z0-9_]+")


def _tokens(text: str) -> set[str]:
    return {t.lower() for t in _TOKEN.findall(text or "")}


class FixtureStore:
    def __init__(self, ag_id: str = "cog-fixture"):
        self.ag = ag_id
        self.latency_ms = 0.0
        self.fail_mode = False
        self.last_error: str | None = None
        self.q_count = 0

    # ---- 测试控制 ----
    @staticmethod
    def reset() -> None:
        _POOL.clear()

    # ---- Index 端口 ----
    def upsert(self, chunk: Chunk, scope: str = "shared", meta: dict | None = None,
               tags: list[str] | None = None) -> str:
        if self.fail_mode:
            self.last_error = "backend_unavailable(upsert)"
            return ""
        eid = "fx-" + hashlib.sha1(
            f"{chunk.doc_id}|{chunk.chunk_id}|{chunk.text}".encode("utf-8")).hexdigest()[:12]
        _POOL[eid] = {
            "id": eid, "text": chunk.text, "scope": scope, "state": "active",
            "tokens": _tokens(chunk.text), "tags": tags or [],
            "meta": {
                "path": (meta or {}).get("path", ""),
                "start_line": chunk.start_line,
                "end_line": chunk.end_line,
                "section": chunk.section_path,
                "hash": chunk.chunk_id,
                "source_kind": (meta or {}).get("source_kind", ""),
                "doc_id": chunk.doc_id,
            },
        }
        return eid

    def tombstone(self, entry_id: str, reason: str = "") -> None:
        if self.fail_mode:
            self.last_error = "backend_unavailable(tombstone)"
            return
        if entry_id in _POOL:
            _POOL[entry_id]["state"] = "tombstone"
            _POOL[entry_id]["tombstone_reason"] = reason

    # ---- Retriever 端口 ----
    def query(self, q: str, k: int = 5, scope: str = "all", user_id: str | None = None) -> list[Hit]:
        self.q_count += 1
        if self.latency_ms:
            time.sleep(self.latency_ms / 1000.0)
        if self.fail_mode:
            # 结构化降级：返回空集 + 错误标记（不抛裸异常，对齐端口公共约定）
            self.last_error = "backend_unavailable(query)"
            return []
        qt = _tokens(q)
        scored = []
        for e in _POOL.values():
            # 软删语义（R-COG-09）：tombstone 仍可检出（供审计），只是降权
            if e["state"] not in ("active", "tombstone"):
                continue
            if scope not in ("all", e["scope"]):
                continue
            inter = len(qt & e["tokens"])
            if inter == 0:
                continue
            score = inter / max(1, len(qt))
            if e["state"] == "tombstone":
                score *= 0.5
            scored.append((round(score, 4), e["id"], e))
        scored.sort(key=lambda x: (-x[0], x[1]))
        out = []
        for score, eid, e in scored[:k]:
            out.append(Hit(entry_id=eid, text=e["text"], score=float(score),
                           channel="fixture", provenance=dict(e["meta"])))
        return out
