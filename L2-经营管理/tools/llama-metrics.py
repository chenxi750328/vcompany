#!/usr/bin/env python3
"""采样 8093（27B KV-lanes llama-server）的 /metrics，落 data/health/llama-metrics.jsonl。

目的（2026-11-30 总裁批准）：把「排队」与「prefill」拆开。
  requests_deferred > 0  ⇒ 有请求在排队等槽（这是 TTFT 的主要成分）
  prompt_seconds_total / prompt_tokens_total ⇒ 真实 prefill 速度
  tokens_predicted_seconds_total / tokens_predicted_total ⇒ 真实 decode 速度

同源纪律：本工具只写文件，web 层只读文件。
退出码：0 正常；2 端点不可达（服务没起/没开 --metrics）；3 解析失败。
"""
import json
import os
import sys
import time
import urllib.request

URL = "http://127.0.0.1:8093/metrics"
OUT = "/home/cx/dptest/data/health/llama-metrics.jsonl"
KEEP_DAYS = 14


def scrape(url=URL, timeout=3):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        body = r.read().decode("utf-8", "replace")
    vals = {}
    for line in body.splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.rsplit(" ", 1)
        if len(parts) != 2:
            continue
        name, val = parts[0].strip(), parts[1].strip()
        # 去掉 "llamacpp:" 前缀与可能的 label 段，统一成裸名
        name = name.split("{")[0]
        for pre in ("llamacpp:", "llama_cpp:", "llama-server:"):
            if name.startswith(pre):
                name = name[len(pre):]
                break
        try:
            vals[name] = float(val)
        except ValueError:
            continue
    if not vals:
        raise ValueError("no metrics parsed")
    return vals


def derive(v):
    """从累计量算速度；样本不足（分母 0）时给 None，不要给 0 冒充。"""
    d = {}
    pt, ptt = v.get("prompt_tokens_total"), v.get("prompt_seconds_total")
    if pt and ptt:
        d["prefill_tps_cum"] = round(pt / ptt, 1)
    dt, dtt = v.get("tokens_predicted_total"), v.get("tokens_predicted_seconds_total")
    if dt and dtt:
        d["decode_tps_cum"] = round(dt / dtt, 1)
    return d


def main():
    now = time.time()
    try:
        v = scrape()
    except Exception as e:  # noqa: BLE001
        print(f"[llama-metrics] 端点不可达: {e}", file=sys.stderr)
        return 2
    row = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(now)),
        "epoch": int(now),
        "processing": int(v.get("requests_processing", 0)),
        "deferred": int(v.get("requests_deferred", 0)),
        "prompt_tokens": int(v.get("prompt_tokens_total", 0)),
        "prompt_cached": int(v.get("prompt_tokens_cached_total", 0)),
        "prompt_seconds": round(v.get("prompt_seconds_total", 0.0), 3),
        "pred_tokens": int(v.get("tokens_predicted_total", 0)),
        "pred_seconds": round(v.get("tokens_predicted_seconds_total", 0.0), 3),
        "n_decode": int(v.get("n_decode_total", 0)),
        "busy_slots": int(v.get("n_busy_slots_per_decode", 0)),
        "prefill_tps": round(v.get("prompt_tokens_seconds", 0.0), 1),
        "decode_tps": round(v.get("predicted_tokens_seconds", 0.0), 1),
    }
    row.update(derive(v))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    # 截断超期行（简单前置裁剪，保留 KEEP_DAYS 天）
    cutoff = now - KEEP_DAYS * 86400
    try:
        with open(OUT, encoding="utf-8") as f:
            rows = [l for l in f if l.strip()]
        keep = []
        for l in rows:
            try:
                if json.loads(l).get("epoch", 0) >= cutoff:
                    keep.append(l)
            except Exception:  # noqa: BLE001
                keep.append(l)
        if len(keep) != len(rows):
            tmp = OUT + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.writelines(keep)
            os.replace(tmp, OUT)
    except OSError:
        pass
    print(f"[llama-metrics] {row['ts']} processing={row['processing']} deferred={row['deferred']} "
          f"prefill_tps={row['prefill_tps']} decode_tps={row['decode_tps']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
