#!/usr/bin/env python3
"""strata-kv-quality.py —— KV 精度对照（int8 vs q4_0）的可复算判据

背景：引擎 API **不支持 logprobs**（实测响应无该字段），teacher-forced 工具（官方 bench 用的
      tools/kv_precision_compare.py）本机缺失 ⇒ **本地算不出 KL / 困惑度**。因此本脚本用
      "任务级"判据替代，并**明确标注 KL 不可得**（不假装）：

  判据①长上下文检索（needle_bench）：在 32k/128k/… 文本中藏词，看模型能否找到 ⇒ 命中率
  判据②贪心一致性：固定 prompt 集、temperature=0，比较两相位的输出（完全一致率 + 最长公共前缀）

要求的四项可复算输出（QWFN1004 提出）：样本数 / prompt 集(hash+内容) / top-1 一致率 / KL 均值
  · KL 均值本地不可得 → 输出 null 并附原因字符串
  · 样本 <5 时 p95 留 null（与门禁同一做法）

用法：
  相位（对已运行的实例采集；相位间由 strata-phase.sh 重启换 --kv）：
    strata-kv-quality.py --tag int8    --out q-int8.json  [--lengths 8k,32k] [--depths 50]
    strata-kv-quality.py --tag q4_0    --out q-q4_0.json
  对照：
    strata-kv-quality.py --compare q-int8.json q-q4_0.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import statistics
import subprocess
import sys
import time
import urllib.request

BASE = "http://127.0.0.1:8080"
MODEL = "qwen3.8-flash-next-q2_0"
NEEDLE = "/home/cx/src/Strata/tools/needle_bench.py"

# 固定 prompt 集（可由 --prompts-file 覆盖）：代码/文档/对话三类
DEFAULT_PROMPTS = [
    ("code",  "用 Python 写一个函数，返回列表中第二大的数；只给代码，不加解释。"),
    ("code2", "下面这段代码有什么 bug？\n```python\ndef f(a):\n    return a[0] + a[-1]\n```\n只回答一行。"),
    ("doc",   "用三句话概括：为什么把 KV cache 从 int8 换成 q4_0 会减少内存占用，但可能影响精度。"),
    ("doc2",  "解释什么是 HNSW 索引，并说明它的两个主要参数。要求 120 字以内。"),
    ("chat",  "我要把一台 24GB 显存的机器同时跑两个大模型，可能遇到什么问题？简短回答。"),
]


def _post(prompt: str, max_tokens: int = 256, temperature: float = 0.0) -> dict:
    # 必须关闭思考：实测只有 chat_template_kwargs.enable_thinking=false 有效
    # （"thinking":false 与 "reasoning":{"enabled":false} 都无效，会返回 reasoning_content 而非答案）
    body = {"model": MODEL, "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens, "temperature": temperature,
            "chat_template_kwargs": {"enable_thinking": False}}
    req = urllib.request.Request(BASE + "/v1/chat/completions",
                                 data=json.dumps(body, ensure_ascii=False).encode(),
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=600) as r:
        d = json.loads(r.read())
    d["_wall_s"] = round(time.time() - t0, 2)
    return d


def _answer(d: dict) -> tuple[str, str, str]:
    """返回 (答案, finish_reason, 不可用原因)。**思考轨迹不算答案**。"""
    ch = (d.get("choices") or [{}])[0]
    m = ch.get("message") or {}
    content = (m.get("content") or "").strip()
    fr = ch.get("finish_reason") or ""
    if not content:
        why = "答案为空"
        if m.get("reasoning_content"):
            why += "（只返回了 reasoning_content，思考未关闭）"
        return "", fr, why
    if fr == "length":
        return content, fr, "被 max_tokens 截断"
    return content, fr, ""


def collect(tag: str, lengths: str, depths: str, prompts: list[tuple[str, str]], max_tokens: int) -> dict:
    out = {"tag": tag, "ts": time.strftime("%Y-%m-%d %H:%M:%S"), "model": MODEL,
           "params": {"max_tokens": max_tokens, "lengths": lengths, "depths": depths},
           "prompt_set": {"n": len(prompts), "ids": [p[0] for p in prompts],
                          "sha256": hashlib.sha256(json.dumps(prompts, ensure_ascii=False).encode()).hexdigest()[:16]},
           "engine_kv": None, "needle": None, "generations": {}, "notes": []}

    # 引擎当前 kv（身份校验：相位跑错会立刻暴露）
    try:
        with urllib.request.urlopen(BASE + "/metrics", timeout=10) as r:
            out["engine_kv"] = ((json.loads(r.read()).get("engine") or {}).get("kv"))
    except Exception as e:
        out["notes"].append(f"metrics 读取失败: {e}")

    # 判据①：长上下文检索
    if pathlib.Path(NEEDLE).exists():
        nout = f"/tmp/needle-{tag}.json"
        cmd = [sys.executable, NEEDLE, "--lengths", lengths, "--depths", depths, "--url", BASE, "--out", nout]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
            rows = []
            if pathlib.Path(nout).exists():
                rows = json.loads(pathlib.Path(nout).read_text())
            elif p.stdout.strip():
                for line in p.stdout.splitlines():
                    m = re.search(r"(length|len)\s*[=:]\s*(\d+).*?(found|hit)\s*[=:]\s*(True|False|yes|no)", line, re.I)
                    if m:
                        rows.append({"length": int(m.group(2)), "found": m.group(4).lower() in ("true", "yes")})
            out["needle"] = {"rows": rows, "n": len(rows),
                             "found_rate": (round(sum(1 for r in rows if r.get("found")) / len(rows), 3) if rows else None),
                             "stdout_tail": p.stdout[-400:], "rc": p.returncode}
        except Exception as e:
            out["notes"].append(f"needle_bench 失败: {e}")
    else:
        out["notes"].append(f"needle_bench 缺失: {NEEDLE}")

    # 判据②：贪心一致性（保存原始输出，供 --compare 比对）
    for pid, prompt in prompts:
        try:
            d = _post(prompt, max_tokens=max_tokens)
            ans, fr, why = _answer(d)
            out["generations"][pid] = {"prompt": prompt, "text": ans, "finish_reason": fr,
                                       "unusable": why, "wall_s": d.get("_wall_s"),
                                       "usage": (d.get("usage") or {})}
        except Exception as e:
            out["generations"][pid] = {"prompt": prompt, "error": str(e)[:200], "unusable": "请求失败"}
    return out


def _prefix_ratio(a: str, b: str) -> float:
    if not a and not b:
        return 1.0
    n = min(len(a), len(b))
    i = 0
    while i < n and a[i] == b[i]:
        i += 1
    return round(i / max(len(a), len(b), 1), 4)


def _p95(xs: list[float]) -> float | None:
    return None if len(xs) < 5 else round(sorted(xs)[max(0, int(len(xs) * 0.95) - 1)], 4)


def compare(a_path: str, b_path: str) -> int:
    a, b = json.loads(pathlib.Path(a_path).read_text()), json.loads(pathlib.Path(b_path).read_text())
    ids = [i for i in a["generations"] if i in b["generations"]]
    excluded = {i: {"a": a["generations"][i].get("unusable", ""), "b": b["generations"][i].get("unusable", "")}
                for i in ids if a["generations"][i].get("unusable") or b["generations"][i].get("unusable")}
    ids = [i for i in ids if i not in excluded]          # 不可用样本不参与一致性计算
    exact, ratios = 0, []
    for i in ids:
        ta, tb = a["generations"][i].get("text", ""), b["generations"][i].get("text", "")
        exact += 1 if ta and ta == tb else 0
        ratios.append(_prefix_ratio(ta, tb))
    res = {
        "prompt_set": a.get("prompt_set"),
        "params": {"a": a.get("params"), "b": b.get("params")},
        "params_match": a.get("params") == b.get("params"),
        "n_samples": len(ids),
        "n_excluded": len(excluded),
        "excluded_reasons": excluded,
        "kv": {"a": a.get("engine_kv"), "b": b.get("engine_kv")},
        "top1_agreement": round(exact / len(ids), 4) if ids else None,
        "prefix_agreement_mean": round(statistics.mean(ratios), 4) if ratios else None,
        "prefix_agreement_p95": _p95(ratios),
        "kl_mean": None,
        "kl_unavailable_reason": "引擎 /v1/chat/completions 不返回 logprobs（实测），且 teacher-forced 工具 "
                                 "tools/kv_precision_compare.py 本机缺失 ⇒ 无法本地计算 KL/困惑度；"
                                 "官方 bench 数字（bench/results/2026-09-27-kv-q4）仅供参照，非同机复算。",
        "needle": {"a": (a.get("needle") or {}).get("found_rate"), "b": (b.get("needle") or {}).get("found_rate"),
                   "rows_a": (a.get("needle") or {}).get("n"), "rows_b": (b.get("needle") or {}).get("n")},
        "generations": {i: {"a": a["generations"][i].get("text", "")[:300],
                            "b": b["generations"][i].get("text", "")[:300]} for i in ids},
    }
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag"); ap.add_argument("--out")
    ap.add_argument("--lengths", default="8k,32k"); ap.add_argument("--depths", default="50")
    ap.add_argument("--max-tokens", type=int, default=256)
    ap.add_argument("--prompts-file"); ap.add_argument("--compare", nargs=2)
    a = ap.parse_args()
    if a.compare:
        return compare(*a.compare)
    if not (a.tag and a.out):
        print(__doc__); return 2
    prompts = DEFAULT_PROMPTS
    if a.prompts_file:
        prompts = [(f"p{i}", l) for i, l in enumerate(pathlib.Path(a.prompts_file).read_text().splitlines()) if l.strip()]
    data = collect(a.tag, a.lengths, a.depths, prompts, a.max_tokens)
    pathlib.Path(a.out).write_text(json.dumps(data, ensure_ascii=False, indent=2))
    print(json.dumps({"tag": data["tag"], "engine_kv": data["engine_kv"],
                      "n_prompts": len(data["generations"]),
                      "needle_found_rate": (data.get("needle") or {}).get("found_rate"),
                      "prompt_set_sha256": data["prompt_set"]["sha256"], "out": a.out}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
