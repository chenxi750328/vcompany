#!/usr/bin/env python3
"""mem0 稳态延迟复测：预热后连写 N 条 + 连查 N 次，给 P50/P95。"""
import json, os, statistics, tempfile, time
import _cli
_cli.parse_args(prog="tools/mem0-bench.py",
                description="mem0 稳态延迟复测：预热后连写 N 条 + 连查 N 次，给 P50/P95。")
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
tmp = tempfile.mkdtemp(prefix="mem0-bench-")
cfg = {
 "embedder": {"provider": "fastembed", "config": {"model": "BAAI/bge-small-zh-v1.5", "embedding_dims": 512}},
 "vector_store": {"provider": "qdrant", "config": {"path": os.path.join(tmp,"q"), "collection_name":"bench", "embedding_model_dims":512}},
 "llm": {"provider": "openai", "config": {"model":"unused","api_key":"unused"}},
}
from mem0 import Memory
t0=time.time(); m=Memory.from_config(cfg); print(f"INIT {time.time()-t0:.1f}s")
# 预热
for i in range(3): m.add(f"预热条目 {i}", user_id="b", infer=False)
adds=[]; N=20
for i in range(N):
    t=time.time(); m.add(f"第{i}条记忆：陈正共负责类脑项目里程碑，参与 smartag 排期", user_id="b", infer=False); adds.append((time.time()-t)*1000)
qs=[]
for i in range(N):
    t=time.time(); m.search(f"谁负责类脑 第{i}次", filters={"user_id":"b"}, limit=3); qs.append((time.time()-t)*1000)
def stat(xs,label):
    xs=sorted(xs)
    print(f"{label} n={len(xs)} P50={statistics.median(xs):.0f}ms P95={xs[int(len(xs)*0.95)-1]:.0f}ms max={xs[-1]:.0f}ms")
stat(adds,"ADD"); stat(qs,"SEARCH")
