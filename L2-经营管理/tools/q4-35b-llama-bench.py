#!/usr/bin/env python3
# ROLE: tool（Qwen4-35B × llama.cpp 压测 · 无 rc 契约）
# -*- coding: utf-8 -*-
"""llama.cpp 侧压测：prefill / decode / 多路并发 / 换出换回。

只依赖 llama-server 的原生 /completion 接口（返回 timings 字段），不要 openai 兼容层。

用法：
  python3 tools/q4-35b-llama-bench.py --port 8094 --corpus /tmp/q4bench/long126k.txt --tokens 120000
  python3 tools/q4-35b-llama-bench.py --port 8094 --lanes 4 --tokens 120000
  python3 tools/q4-35b-llama-bench.py --port 8094 --swap-test

判据打印（每行一个数，便于归档对比）：
  PREFLOW  <tok/s>   单路 prefill
  DECODE   <tok/s>   单路 decode
  LANES4   <tok/s>   4 路并发时每路 prefill 均值 + 聚合
  SWAP     <s>       被挤出后再回来所需的墙钟时间
"""
import argparse
import json
import threading
import time
import urllib.request
from pathlib import Path


def post(port: int, path: str, body: dict, timeout: int = 900) -> dict:
    req = urllib.request.Request(
        f'http://127.0.0.1:{port}{path}', data=json.dumps(body).encode(),
        headers={'Content-Type': 'application/json'}, method='POST')
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def make_prompt(corpus: str, tokens: int, offset: int = 0) -> str:
    """按 1.5 字符/token 估（中文实测比），从 offset 处切，跨尾时回卷。"""
    need = int(tokens * 1.5)
    if len(corpus) < need:
        return corpus
    start = offset % max(1, len(corpus) - need)
    return corpus[start:start + need]


def run_once(port: int, prompt: str, n_predict: int = 32) -> dict:
    t0 = time.time()
    r = post(port, '/completion', {'prompt': prompt, 'n_predict': n_predict,
                                   'temperature': 0, 'cache_prompt': True})
    wall = time.time() - t0
    t = r.get('timings') or {}
    return {'wall': wall,
            'prompt_n': t.get('prompt_n'), 'prompt_ms': t.get('prompt_ms'),
            'prompt_tps': t.get('prompt_per_second'),
            'gen_n': t.get('predicted_n'), 'gen_ms': t.get('predicted_ms'),
            'gen_tps': t.get('predicted_per_second'),
            'cached': int(t.get('cache_n') or 0)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8094)
    ap.add_argument('--corpus', default='/tmp/q4bench/long126k.txt')
    ap.add_argument('--tokens', type=int, default=120000)
    ap.add_argument('--lanes', type=int, default=1)
    ap.add_argument('--repeat', type=int, default=1)
    ap.add_argument('--mode', choices=['mixed', 'prefill', 'decode'], default='mixed',
                    help='prefill=n_predict 1 只量预填；decode=短 prompt 长输出只量解码')
    ap.add_argument('--n-predict', type=int, default=0)
    ap.add_argument('--swap-test', action='store_true')
    ap.add_argument('--out', default='')
    a = ap.parse_args()

    corpus = Path(a.corpus).read_text(encoding='utf8', errors='ignore')
    res = {'cfg': vars(a)}

    if a.swap_test:
        half = a.tokens // 2
        pa = make_prompt(corpus, half, 0)
        pb = make_prompt(corpus, half, len(pa) + 10)          # 与 A 不重叠
        print('SWAP 第1步：A 冷启动')
        ra = run_once(a.port, pa)
        print(f"  A prompt_n={ra['prompt_n']} prefill={ra['prompt_tps']} tok/s wall={ra['wall']:.2f}s")
        print('SWAP 第2步：B 把 A 挤出')
        rb = run_once(a.port, pb)
        print(f"  B prompt_n={rb['prompt_n']} prefill={rb['prompt_tps']} tok/s wall={rb['wall']:.2f}s")
        print('SWAP 第3步：A 回来')
        ra2 = run_once(a.port, pa)
        speed = (ra2['prompt_n'] or 0) / max(ra2['wall'], 1e-6)
        verdict = 'PASS' if ra2['wall'] < 0.5 * ra['wall'] and (ra2['cached'] or 0) > 0 else 'FAIL'
        print(f"  A' wall={ra2['wall']:.2f}s cached={ra2['cached']} "
              f"（重算需约 {ra['wall']:.1f}s）⇒ {ra2['wall']/max(ra['wall'],1e-6):.2f}× {verdict}")
        print(f"SWAP {ra2['wall']:.2f}  (restore {speed:.0f} tok/s)")
        res['swap'] = {'A': ra, 'B': rb, 'A2': ra2, 'verdict': verdict}
        if a.out:
            Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf8')
        return 0 if verdict == 'PASS' else 1

    # 阶段化：prefill 用 n_predict=1（只量预填），decode 用短 prompt + 长输出（预填可忽略）
    npred = a.n_predict or (1 if a.mode == 'prefill' else (256 if a.mode == 'decode' else 32))
    toks = a.tokens if a.mode != 'decode' else 400

    if a.lanes > 1:
        print(f'LANES{a.lanes} 并发：{a.lanes} 路 × {toks} token（mode={a.mode} n_predict={npred}）')
        outs = [None] * a.lanes
        def worker(i):
            p = make_prompt(corpus, toks, i * toks * 2)
            outs[i] = run_once(a.port, p, npred)
        ths = [threading.Thread(target=worker, args=(i,)) for i in range(a.lanes)]
        t0 = time.time()
        [t.start() for t in ths]; [t.join() for t in ths]
        wall = time.time() - t0
        if a.mode == 'decode':
            # 解码聚合：总生成 token / 墙钟（这才是四路要不要排队的关键数）
            gen = sum((o['gen_n'] or 0) for o in outs)
            print(f"  每条 {', '.join(f"{(o['gen_tps'] or 0):.1f}" for o in outs)} tok/s；"
                  f"合计生成 {gen} token / {wall:.1f}s ⇒ 聚合 {gen/max(wall,1e-6):.1f} tok/s")
            print(f'LANES{a.lanes}_DECODE  {gen/max(wall,1e-6):.1f}')
            res['lanes'] = {'each': [o['gen_tps'] for o in outs], 'agg': gen/max(wall,1e-6),
                            'wall': wall, 'raw': outs}
        else:
            each = [o['prompt_tps'] or 0 for o in outs]
            agg = sum((o['prompt_n'] or 0) for o in outs) / max(wall, 1e-6)
            print(f"  每路 {', '.join(f'{x:.0f}' for x in each)} tok/s；聚合 {agg:.0f} tok/s；墙钟 {wall:.1f}s")
            print(f'LANES{a.lanes}  {agg:.0f}  (每路 {sum(each)/len(each):.0f})')
            res['lanes'] = {'each': each, 'agg': agg, 'wall': wall, 'raw': outs}
        if a.out:
            Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf8')
        return 0

    best = None
    for r in range(a.repeat):
        p = make_prompt(corpus, toks, r * toks * 2)
        o = run_once(a.port, p, npred)
        print(f"  第{r+1}次 prompt_n={o['prompt_n']} prefill={o['prompt_tps']} tok/s "
              f"decode={o['gen_tps']} tok/s wall={o['wall']:.2f}s")
        best = o if best is None else best
        res.setdefault('runs', []).append(o)
    print(f"PREFLOW  {best['prompt_tps']:.1f}")
    print(f"DECODE   {best['gen_tps']:.1f}")
    if a.out:
        Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
