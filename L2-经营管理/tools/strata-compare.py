#!/usr/bin/env python3
"""strata-compare —— 对照两份 fixed-smoke JSON（基线 vs 变体）"""
import json
import sys

KEYS = ["kv", "decode_p50", "decode_p95", "prefill_p50", "agg_tok_s",
        "rss_mib", "gpu_used_mib", "vram_free_mib", "expert_slots", "expert_cache_mib"]


def load(p):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception as e:
        return {"__error__": str(e)}


def main() -> int:
    import _cli
    _cli.parse_args(prog="tools/strata-compare.py",
                    description="strata-compare —— 对照两份 fixed-smoke JSON（基线 vs 变体）")
    if len(sys.argv) < 3:
        print("用法: strata-compare.py <基线.json> <变体.json>")
        return 2
    b, v = load(sys.argv[1]), load(sys.argv[2])
    if "__error__" in b or "__error__" in v:
        print(f"对照失败: base={b.get('__error__')} variant={v.get('__error__')}")
        return 1
    print(f"  {'指标':<16}{'基线':<14}{'变体':<14}变化")
    for k in KEYS:
        x, y = b.get(k), v.get(k)
        d = ""
        if isinstance(x, (int, float)) and isinstance(y, (int, float)) and x:
            try:
                d = f"{(y - x) / x * 100:+.1f}%"
            except Exception:
                pass
        print(f"  {k:<16}{str(x):<14}{str(y):<14}{d}")
    print(f"  {'decode 序列':<16}{b.get('decode_tok_s')} → {v.get('decode_tok_s')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
