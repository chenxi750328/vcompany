#!/usr/bin/env python3
"""Strata inference smoke test: latency, throughput, prefix reuse, concurrency."""
import json
import time
import urllib.request
import _cli
_cli.parse_args(prog="tools/strata-smoke-test.py",
                description="Strata inference smoke test: latency, throughput, prefix reu")

BASE = "http://127.0.0.1:8080/v1/chat/completions"
MODEL = "qwen3.8-flash-next-q2_0"


def call(prompt, max_tokens=400, stream=False, timeout=300):
    body = json.dumps({
        "model": MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "stream": stream,
    }).encode()
    req = urllib.request.Request(BASE, data=body, headers={"Content-Type": "application/json"})
    t0 = time.time()
    if not stream:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read())
        dt = time.time() - t0
        usage = data.get("usage", {})
        text = (data.get("choices") or [{}])[0].get("message", {}).get("content", "")
        return dict(total_s=dt, out=usage.get("completion_tokens"), inp=usage.get("prompt_tokens"),
                    cached=(usage.get("prompt_tokens_details") or {}).get("cached_tokens"),
                    chars=len(text or ""), text=(text or "")[:80])
    ttft = None
    chunks = 0
    with urllib.request.urlopen(req, timeout=timeout) as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            if ttft is None:
                ttft = time.time() - t0
            chunks += 1
    dt = time.time() - t0
    return dict(total_s=dt, ttft_s=ttft, chunks=chunks)


def show(tag, r):
    if "ttft_s" in r:
        print(f"  {tag}: TTFT {r['ttft_s']:.2f}s  总 {r['total_s']:.1f}s  chunks {r['chunks']}")
    else:
        cached = r["cached"]
        print(f"  {tag}: 总 {r['total_s']:.1f}s  输入 {r['inp']} tok (缓存 {cached})  输出 {r['out']} tok"
              f"  → {r['out']/max(1e-9, r['total_s']):.1f} tok/s")


P1 = "解释一下 GPU 显存带宽对自回归解码速度的影响，300 字左右。"

print("=== A. 冷启动（首次请求，需建前缀）===")
show("A1", call(P1, 300))

print("=== B. 相同请求再来一次（测前缀复用）===")
show("B1", call(P1, 300))
show("B2", call(P1, 300))

print("=== C. 流式（测 TTFT）===")
show("C1", call(P1, 200, stream=True))

print("=== D. 长提示（~6K 字符）===")
long_prompt = ("以下是一段技术资料，请总结要点：\n" + ("GPU 推理涉及显存带宽、KV 缓存、批处理、专家缓存等技术细节。" * 200))
show("D1", call(long_prompt, 200))
show("D2", call(long_prompt, 200))
