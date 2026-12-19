"""COG 端口契约 v1 —— 主干只依赖这些 Protocol，不依赖任何具体技术。

对应文档 docs/05-design/COG可替换组件架构_V1.md §1。
换任何底层实现 = 提供新 adapter + 改 config，不改主干。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, Sequence


# ---------- 数据结构（跨端口统一） ----------

@dataclass
class Document:
    doc_id: str
    kind: str                      # md | docx | session | code | text
    text: str
    meta: dict[str, Any] = field(default_factory=dict)   # path / mtime / owner …


@dataclass
class Chunk:
    chunk_id: str
    doc_id: str
    text: str
    start_line: int
    end_line: int
    section_path: str = ""
    overlap: int = 0


@dataclass
class Hit:
    entry_id: str
    text: str
    score: float
    channel: str = ""              # dense | sparse | exact | seat | shared
    provenance: dict[str, Any] = field(default_factory=dict)


@dataclass
class Fact:
    subject: str
    predicate: str
    object: str
    text: str
    evidence: str = ""
    confidence: float = 0.5


# ---------- 八个端口 ----------

class Source(Protocol):
    def read(self, locator: str) -> Document: ...


class Chunker(Protocol):
    def split(self, doc: Document) -> list[Chunk]: ...


class Index(Protocol):
    def upsert(self, chunk: Chunk, scope: str, meta: dict[str, Any]) -> str: ...
    def tombstone(self, entry_id: str, reason: str) -> None: ...


class Retriever(Protocol):
    def query(self, q: str, k: int, scope: str) -> list[Hit]: ...


class Reranker(Protocol):
    latency_class: str             # fast(<50ms) | slow(>500ms)
    def rerank(self, q: str, hits: list[Hit]) -> list[Hit]: ...


class Distiller(Protocol):
    def distill(self, text: str) -> list[Fact]: ...


class Injector(Protocol):
    def render(self, hits: list[Hit], budget_tokens: int) -> dict[str, Any]: ...


class Embedder(Protocol):
    """向量由 Index 后端负责时可为 None（mem0 内部处理嵌入）。"""
    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...
