#!/usr/bin/env python3
"""mem0 自测：WSL 本地，CPU 嵌入（fastembed ONNX + bge-small-zh-v1.5），infer=False 不调 LLM。"""
import json, os, tempfile, time
import _cli
_cli.parse_args(prog="tools/mem0-selftest.py",
                description="mem0 自测：WSL 本地，CPU 嵌入（fastembed ONNX + bge-small-zh-v1.5），in")
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

tmp = tempfile.mkdtemp(prefix="mem0-selftest-")
cfg = {
    "embedder": {"provider": "fastembed",
                 "config": {"model": "BAAI/bge-small-zh-v1.5", "embedding_dims": 512}},
    "vector_store": {"provider": "qdrant",
                     "config": {"path": os.path.join(tmp, "qdrant"),
                                "collection_name": "selftest", "embedding_model_dims": 512}},
    "llm": {"provider": "openai", "config": {"model": "unused", "api_key": "unused"}},
}
from mem0 import Memory
t0 = time.time(); m = Memory.from_config(cfg); t1 = time.time()
print(f"INIT {t1-t0:.1f}s")
facts = [
    "陈正共是类脑项目的 PL，同时参与 smartag 项目",
    "陈小九是 VP，负责派单与验收",
    "陈正霞负责 tigertrade 项目",
    "TSK-DEL-0330 是刷新 SmartAG 迭代方案的任务，产出 docs/05-design/SmartAG迭代方案_V2.md",
]
t2 = time.time()
for f in facts:
    m.add(f, user_id="selftest", infer=False)
t3 = time.time()
print(f"ADD {len(facts)} 条 {t3-t2:.2f}s → {(t3-t2)/len(facts)*1000:.0f} ms/条")
for q in ["谁负责类脑", "派单和验收归谁", "TSK-DEL-0330", "tigertrade 谁管"]:
    t4 = time.time()
    r = m.search(q, filters={"user_id": "selftest"}, limit=2)
    items = r.get("results", r) if isinstance(r, dict) else r
    dt = (time.time()-t4)*1000
    top = items[0] if items else {}
    print(f"SEARCH {q!r} {dt:.0f}ms → {str(top.get('memory'))[:44]} score={top.get('score')}")
