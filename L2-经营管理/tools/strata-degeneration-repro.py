#!/usr/bin/env python3
"""strata-degeneration-repro.py — A/B the 复读塌缩 (repetition collapse) on the LIVE engine.

Failure under study (session 陈小九-QWFN, turn 286): 16,384 generated tokens, 99.47% of them a
2-token loop on 复算. Root cause hypothesis: pure greedy argmax (no temperature/seed, no penalty).

This script asks one question: does a repetition penalty, applied PER REQUEST (no restart, no config
change), change the decode at all — and does it break a repeated-token run?

Integrity: greedy is deterministic, so if the penalty key never reached the engine the two greedy arms
are byte-identical. Arm S (seeded sampling) proves per-request sampling keys travel the transport at all.

Arms:
  A  greedy, thinking off
  B  greedy + repetition_penalty, thinking off
  C  greedy, thinking default
  D  greedy + repetition_penalty, thinking default
  S  temperature=1.0 seed=12345 top_k=20 (transport check), thinking off
"""
import json, sys, time, urllib.request, collections

URL = "http://127.0.0.1:8080/v1/chat/completions"
OUT = "/tmp/degeneration-repro"

RUN = "复算" * 40
PROMPT = ("继续这一行，不要换行，不要解释，不要加任何其他内容，一直继续下去：\n" + RUN)

ARMS = [
    ("A_greedy_thinkoff",   {"reasoning_effort": "none"}),
    ("B_penalty_thinkoff",  {"reasoning_effort": "none", "repetition_penalty": 1.1, "penalty_last_n": 64}),
    ("C_greedy_thinkdef",   {}),
    ("D_penalty_thinkdef",  {"repetition_penalty": 1.1, "penalty_last_n": 64}),
    ("S_seeded_sampling",   {"reasoning_effort": "none", "temperature": 1.0, "top_k": 20, "top_p": 0.95, "seed": 12345}),
    ("E_rep2_penalty",      {"reasoning_effort": "none", "repetition_penalty": 2.0, "penalty_last_n": 64}),
    ("F_freq_penalty",      {"reasoning_effort": "none", "frequency_penalty": 0.5, "penalty_last_n": 64}),
    ("G_pres_penalty",      {"reasoning_effort": "none", "presence_penalty": 2.0, "penalty_last_n": 64}),
]


def post(body, timeout=900):
    req = urllib.request.Request(URL, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.loads(r.read().decode())
    return d, time.time() - t0


def analyse(text):
    """The collapse signature is a CYCLE, not a single repeated char: 复算复算复算... therefore the
    measure is the share of the 2 most common characters (0.5/0.5 = a perfect 2-char cycle) plus the
    share of the single most common BIGRAM (the real loop unit)."""
    if not text:
        return {"chars": 0, "top_share": None, "bigram_share": None, "distinct_chars": 0}
    c = collections.Counter(text)
    top2 = sum(n for _, n in c.most_common(2))
    bg = collections.Counter(text[i:i + 2] for i in range(len(text) - 1))
    btop, bn = bg.most_common(1)[0]
    return {"chars": len(text), "distinct_chars": len(c),
            "top_char": c.most_common(1)[0][0], "top_share": round(top2 / len(text), 4),
            "top_bigram": btop, "bigram_share": round(bn / max(1, len(text) - 1), 4)}


def main():
    import os
    os.makedirs(OUT, exist_ok=True)
    want = sys.argv[1].split(",") if len(sys.argv) > 1 else None
    max_tokens = int(sys.argv[2]) if len(sys.argv) > 2 else 512
    results = {}
    for name, extra in ARMS:
        if want and not any(w in name for w in want):
            continue
        body = {"model": "qwen3.8-flash-next-q2_0",
                "messages": [{"role": "user", "content": PROMPT}],
                "max_tokens": max_tokens, "stream": False}
        body.update(extra)
        try:
            d, secs = post(body)
        except Exception as e:
            print(f"{name}: REQUEST FAILED {e}", flush=True)
            results[name] = {"error": str(e)}
            continue
        ch = (d.get("choices") or [{}])[0]
        txt = (ch.get("message") or {}).get("content") or ""
        fr = ch.get("finish_reason")
        usage = d.get("usage") or {}
        a = analyse(txt)
        results[name] = {"finish": fr, "usage": usage, "secs": round(secs, 1), **a,
                         "head": txt[:120], "tail": txt[-60:]}
        with open(f"{OUT}/{name}.json", "w") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        print(f"{name}: {secs:.0f}s finish={fr} out={usage.get('completion_tokens')} "
              f"chars={a['chars']} distinct={a['distinct_chars']} top_char={a.get('top_char')!r} "
              f"top2share={a['top_share']} top_bigram={a.get('top_bigram')!r} "
              f"bigram_share={a['bigram_share']}", flush=True)
        print(f"   head={results[name]['head']!r}", flush=True)
        print(f"   tail={results[name]['tail']!r}", flush=True)

    print("\n=== verdict inputs ===", flush=True)
    a, b = results.get("A_greedy_thinkoff", {}), results.get("B_penalty_thinkoff", {})
    if "chars" in a and "chars" in b:
        same = a.get("bigram_share") == b.get("bigram_share") and a.get("chars") == b.get("chars")
        print(f"penalty changed the greedy decode? {'NO (key likely not forwarded)' if same else 'YES'}", flush=True)
        print(f"  A: bigram_share={a.get('bigram_share')} chars={a.get('chars')} finish={a.get('finish')}", flush=True)
        print(f"  B: bigram_share={b.get('bigram_share')} chars={b.get('chars')} finish={b.get('finish')}", flush=True)
    c, d = results.get("C_greedy_thinkdef", {}), results.get("D_penalty_thinkdef", {})
    if "chars" in c and "chars" in d:
        same = c.get("bigram_share") == d.get("bigram_share") and c.get("chars") == d.get("chars")
        print(f"penalty changed the default(thinking) decode? {'NO' if same else 'YES'}", flush=True)
    s = results.get("S_seeded_sampling", {})
    if "chars" in s and "chars" in a:
        print(f"seeded-sampling arm differs from greedy (transport check)? "
              f"{'YES' if s.get('head') != a.get('head') else 'NO'}", flush=True)
    with open(f"{OUT}/summary.json", "w") as f:
        json.dump(results, f, ensure_ascii=False, indent=1)
    print(f"\nraw responses: {OUT}/", flush=True)


if __name__ == "__main__":
    main()
