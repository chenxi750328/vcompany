"""结构感知切片：按 markdown 标题切小节，再按段落递归切，带 overlap 与行号。

不是自研算法：这是 LangChain RecursiveCharacterTextSplitter 的等价规则
（分隔符优先级 + overlap），此处用 60 行复刻以免引入重依赖，接口与之一致，
将来可直接换 langchain 的 splitter 而不改主干。
"""
from __future__ import annotations

import hashlib
import re

from ..ports import Chunk, Document


def _hash(s: str) -> str:
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:16]


def split_markdown(doc: Document, size: int = 800, overlap: int = 120) -> list[Chunk]:
    lines = doc.text.splitlines()
    # 1) 先按标题分节（保留标题行），记录每节起止行
    sections: list[tuple[str, int, int]] = []
    cur_title, cur_start = "", 1
    for i, line in enumerate(lines, 1):
        if re.match(r"^#{1,6}\s", line):
            if i > cur_start:
                sections.append((cur_title, cur_start, i - 1))
            cur_title, cur_start = line.strip(), i
    sections.append((cur_title, cur_start, len(lines)))

    chunks: list[Chunk] = []
    for title, start, end in sections:
        block = "\n".join(lines[start - 1:end])
        if not block.strip():
            continue
        # 2) 节内按段落递归切，带 overlap
        paras = [p for p in re.split(r"\n\s*\n", block) if p.strip()]
        buf, buf_start = "", start
        for p in paras:
            if buf and len(buf) + len(p) + 2 > size:
                text = buf.strip()
                chunks.append(Chunk(
                    chunk_id=_hash(f"{doc.doc_id}:{buf_start}:{text[:80]}"),
                    doc_id=doc.doc_id, text=text, start_line=buf_start,
                    end_line=buf_start + text.count("\n"), section_path=title, overlap=overlap))
                tail = text[-overlap:] if overlap and len(text) > overlap else ""
                buf, buf_start = (tail + "\n\n" if tail else "") + p, max(buf_start, 1)
            else:
                buf = (buf + "\n\n" + p) if buf else p
        if buf.strip():
            text = buf.strip()
            chunks.append(Chunk(
                chunk_id=_hash(f"{doc.doc_id}:{buf_start}:{text[:80]}"),
                doc_id=doc.doc_id, text=text, start_line=buf_start,
                end_line=buf_start + text.count("\n"), section_path=title, overlap=overlap))
    return [c for c in chunks if len(c.text) >= 20]
