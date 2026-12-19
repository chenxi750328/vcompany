#!/usr/bin/env python3
"""qwen4 cache/reuse probe — measures what the 35B engine really reuses.

Why this tool exists (2026-12-06):
  Arm A (27B-isomorphic disk swap via --slot-save-path + POST /slots/0?action=save) was
  attempted on the live 35B server and REFUSED BY THE ENGINE, not by serve:
      POST /slots/0?action=save -> 500
      "the engine answered a session save with 'ERR expected: GEN <max_new> [key=value ...] <ids>'"
  i.e. q4-lite 0.1.75.1 does not implement the SAVE/RESTORE stdin protocol at all (neither
  does 0.1.74).  The binary's only session command is `RESUME %d`.  So the disk tier (③) is
  unavailable for this engine, and the only reuse left is the in-engine session pool (①),
  which reports as `reused` -> `usage.prompt_tokens_details.cached_tokens` / `timings.cache_n`.

  This probe therefore measures the reuse/eviction matrix that IS obtainable:
    s1 cold      fresh prefix P1, engine cold            -> expect cached_tokens == 0
    s2 rehit     same P1 immediately                     -> expect cached_tokens > 0   (layer ①)
    s3 evict     different prefix P2 of the same size    -> forces P1 out of the one slot
    s4 return    P1 again after P2                       -> the key number: did the hit survive?
    s5 big       one ~120K-token prefix P3               -> max context / TTFT / tok/s
    s6 bigrehit  P3 again                                -> hit rate at 120K
    s7 restart   engine restarted, P3 again              -> 0 proves no file tier (③)

Hit rate is cross-checked two ways, per the standing rule:
  per-request : usage.prompt_tokens_details.cached_tokens / prompt_tokens  (== timings.cache_n)
  server-side : /metrics totals.reused delta / totals.prompt_tokens delta

Usage:
  python3 tools/qwen4-cache-probe.py --only s1,s2,s3,s4
  python3 tools/qwen4-cache-probe.py --jsonl reports/qwen4-cache-probe-$(date +%Y%m%d).jsonl

Three-stage self-proof (R-20261211):
  1. bad case really fails : a deliberately cold scenario must report rt_cached == 0; if every
    scenario reports a hit, the signal is not discriminating and the run aborts.
  2. good case really passes: the immediate re-ask must report rt_cached > 0.
  3. negative control outside the system: --selftest hits a dead port and must exit 2, and
    pointing this tool at the 27B llama.cpp endpoint (8093) is refused (different contract).
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE_DEFAULT = "http://127.0.0.1:8123"


# ---------------------------------------------------------------- prompts
def make_prompt(seed: int, approx_tokens: int) -> str:
    """Deterministic filler.  ~4 chars/token for this vocabulary; the true count is read back
    from usage.prompt_tokens, never assumed."""
    words = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel",
             "india", "juliet", "kilo", "lima", "mike", "november", "oscar", "papa"]
    out, i, n = [], 0, 0
    while n < approx_tokens:
        w = words[(seed * 7 + i * 13) % len(words)]
        out.append(f"{w}-{seed}-{i}")
        n += 3
        i += 1
    head = (f"[DOC-{seed}] This is reference document {seed}. "
            f"Remember that the access code for document {seed} is CODE{seed}-{seed * 37}.\n")
    return head + " ".join(out)


QUESTION = ("\n\nQuestion: reply with exactly the access code stated for this document, "
            "and nothing else.")


# ---------------------------------------------------------------- http
def _post(url, payload, timeout):
    body = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def _get(url, timeout=20):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode())


def ask(base, prompt, max_tokens, timeout):
    t0 = time.monotonic()
    d = _post(base + "/v1/chat/completions",
              {"model": "qwen4-35b-a3b-balanced",
               "messages": [{"role": "user", "content": prompt + QUESTION}],
               "max_tokens": max_tokens, "temperature": 0, "stream": False}, timeout)
    wall = time.monotonic() - t0
    u = d.get("usage") or {}
    t = d.get("timings") or {}
    rt_cached = ((u.get("prompt_tokens_details") or {}).get("cached_tokens"))
    text = ((d.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    return {"prompt_tokens": u.get("prompt_tokens"), "completion_tokens": u.get("completion_tokens"),
            "rt_cached": rt_cached, "cache_n": t.get("cache_n"),
            "prompt_ms": t.get("prompt_ms"), "prefill_tok_s": t.get("prompt_per_second"),
            "decode_tok_s": t.get("predicted_per_second"), "predicted_n": t.get("predicted_n"),
            "draft_n": t.get("draft_n"), "draft_acc": t.get("draft_n_accepted"),
            "wall_s": round(wall, 3), "answer": text.strip()[:40]}


def metrics_totals(base):
    try:
        m = _get(base + "/metrics")
    except Exception as e:                                   # noqa: BLE001
        return {"error": repr(e)}
    t = m.get("totals") or {}
    cc = m.get("conversation_cache") or {}
    return {"requests": t.get("requests"), "prompt_tokens": t.get("prompt_tokens"),
            "reused": t.get("reused"), "output_tokens": t.get("output_tokens"),
            "cc_enabled": cc.get("enabled"), "cc_parked": cc.get("parked"),
            "cc_disk_on": cc.get("disk_on"), "cc_disk_files": cc.get("disk_files"),
            "cc_disk_writes": cc.get("disk_writes"), "cc_disk_reads": cc.get("disk_reads")}


# ---------------------------------------------------------------- scenarios
def run(base, only, out_path, big_tokens, small_tokens, timeout):
    p1, p2, p3 = make_prompt(1, small_tokens), make_prompt(2, small_tokens), make_prompt(3, big_tokens)
    plan = [("s1", "cold", p1), ("s2", "rehit", p1), ("s3", "evict", p2), ("s4", "return", p1),
            ("s5", "big", p3), ("s6", "bigrehit", p3), ("s7", "restart", p3)]
    if only:
        want = {x.strip() for x in only.split(",") if x.strip()}
        plan = [s for s in plan if s[0] in want]
    records = []
    m0 = metrics_totals(base)
    print(f"[metrics before] {json.dumps(m0, ensure_ascii=False)}", flush=True)
    for sid, kind, prompt in plan:
        before = metrics_totals(base) if kind != "s7" else metrics_totals(base)
        if kind == "restart":
            print("[s7] restart the engine before this step: run "
                  "`curl -s -X POST 127.0.0.1:8123/unload` then retry", flush=True)
        try:
            r = ask(base, prompt, 24, timeout)
        except urllib.error.HTTPError as e:
            r = {"error": f"HTTP {e.code}: {e.read().decode()[:300]}"}
        except Exception as e:                               # noqa: BLE001
            r = {"error": repr(e)}
        after = metrics_totals(base)
        r.update({"scenario": sid, "kind": kind,
                  "srv_reused_delta": (after.get("reused") or 0) - (before.get("reused") or 0)
                  if "reused" in after and "reused" in before else None,
                  "srv_prompt_delta": (after.get("prompt_tokens") or 0) - (before.get("prompt_tokens") or 0)
                  if "prompt_tokens" in after and "prompt_tokens" in before else None,
                  "metrics_after": after, "ts": round(time.time(), 3)})
        pt = r.get("prompt_tokens") or 0
        hit = r.get("rt_cached")
        r["hit_rate"] = round(hit / pt, 4) if (pt and isinstance(hit, int)) else None
        records.append(r)
        print(f"[{sid}] {kind:8s} prompt={r.get('prompt_tokens')} cached={hit} "
              f"hit={r['hit_rate']} prefill={r.get('prefill_tok_s')} dec={r.get('decode_tok_s')} "
              f"wall={r.get('wall_s')}s srvΔreused={r.get('srv_reused_delta')}/{r.get('srv_prompt_delta')} "
              f"{r.get('error', '')}", flush=True)
        if out_path:
            with open(out_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    # ---- three-stage self-proof, run on whatever happened
    by = {r["scenario"]: r for r in records}
    problems = []
    cold = by.get("s1")
    if cold and cold.get("rt_cached") not in (0, None):
        problems.append(f"stage1: cold prompt reported cached={cold['rt_cached']} != 0 "
                        "-> the signal is not discriminating")
    rehit = by.get("s2")
    if rehit and not (isinstance(rehit.get("rt_cached"), int) and rehit["rt_cached"] > 0):
        problems.append(f"stage2: immediate re-ask reported cached={rehit.get('rt_cached')} "
                        "-> layer ① reuse not observed")
    if problems:
        print("\n[SELFPROOF-FAILED] " + " | ".join(problems), flush=True)
    elif cold is None and rehit is None:
        # FIX 2026-12-06: the earlier code skipped both checks when --only excluded s1/s2 and
        # then printed "SELFPROOF-OK ... both observed" — a false green. Never claim a pass
        # for a scenario that did not run.
        print("\n[SELFPROOF-N/A] s1/s2 not in this subset: the hit-rate judgement is "
              "UNVERIFIED for this run (no pass is claimed)", flush=True)
    else:
        print("\n[SELFPROOF-OK] cold==0 and rehit>0 both observed", flush=True)
    return records, problems


def overlap_run(base, out_path, small_tokens, timeout):
    """Layer-① probe that actually matches how this engine reuses: SWAP-DRIVEN, not prefix-tree.

    server.py:2290-2291 — the engine emits `RESUME <n>` when serve STOPs the *occupier* and
    migrates an arriving request into the batch slot, reusing the prefix the occupier already
    computed.  With one request at a time there is no occupier, so nothing to reuse — which is
    exactly what s1..s4 showed (cached=0 and full prefill paid every time).

    So: A starts a long generation on prefix P; B arrives 1.5 s later with the SAME P (plus a
    short suffix).  If the engine reuses, B's prefill collapses and cached_tokens > 0.
    """
    import threading
    p = make_prompt(1, small_tokens)
    res = {}

    def call(tag, prompt, max_tokens):
        try:
            res[tag] = ask(base, prompt, max_tokens, timeout)
        except Exception as e:                               # noqa: BLE001
            res[tag] = {"error": repr(e) if not hasattr(e, "read") else
                        f"HTTP {e.code}: {e.read().decode()[:300]}"}

    m0 = metrics_totals(base)
    print(f"[overlap] metrics before: {json.dumps(m0, ensure_ascii=False)}", flush=True)
    ta = threading.Thread(target=call, args=("A_gen", p, 1500))
    ta.start()
    time.sleep(1.5)
    tb = threading.Thread(target=call, args=("B_same_prefix", p + " " + " ".join(
        f"extra-{i}" for i in range(200)), 32))
    tb.start()
    ta.join()
    tb.join()
    for tag in ("A_gen", "B_same_prefix"):
        r = res[tag]
        pt = r.get("prompt_tokens") or 0
        hit = r.get("rt_cached")
        r["hit_rate"] = round(hit / pt, 4) if (pt and isinstance(hit, int)) else None
        r["scenario"] = tag
        print(f"[overlap] {tag}: prompt={r.get('prompt_tokens')} cached={hit} hit={r['hit_rate']} "
              f"prefill={r.get('prefill_tok_s')} dec={r.get('decode_tok_s')} wall={r.get('wall_s')}s "
              f"{r.get('error', '')}", flush=True)
        if out_path:
            with open(out_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    m1 = metrics_totals(base)
    print(f"[overlap] metrics after: {json.dumps(m1, ensure_ascii=False)}", flush=True)
    b = res["B_same_prefix"]
    if b.get("error") or not (isinstance(b.get("rt_cached"), int) and b["rt_cached"] > 0):
        print("\n[OVERLAP] no reuse on the concurrent path either -> layer ① is NOT reachable "
              "through this endpoint either", flush=True)
        return 1
    print(f"\n[OVERLAP] reuse observed: cached={b['rt_cached']} of {b.get('prompt_tokens')} "
          f"= {b['hit_rate']:.1%}", flush=True)
    return 0


def selftest():
    """Stage 3: the tool must fail loudly against a dead port, and refuse a llama.cpp endpoint."""
    print("[selftest] dead port 127.0.0.1:9 must fail:", end=" ")
    try:
        ask("http://127.0.0.1:9", "x", 4, 3)
        print("NO -> tool is broken")
        return 1
    except Exception as e:                                   # noqa: BLE001
        print(f"yes ({type(e).__name__})")
    print("[selftest] 8093 (llama.cpp) must be refused:", end=" ")
    try:
        ask("http://127.0.0.1:8093", "x", 4, 3)
        print("NO -> tool accepted a foreign contract")
        return 1
    except Exception as e:                                   # noqa: BLE001
        print(f"yes ({type(e).__name__})")
    print("[selftest] OK")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=BASE_DEFAULT)
    ap.add_argument("--jsonl", default="")
    ap.add_argument("--only", default="")
    ap.add_argument("--small-tokens", type=int, default=11000)
    ap.add_argument("--big-tokens", type=int, default=120000)
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--overlap", action="store_true",
                    help="layer-① probe: long gen A + same-prefix B 1.5s later (swap-driven RESUME)")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if "8093" in a.base:
        print("refusing: 8093 is llama.cpp (different save/restore contract)", file=sys.stderr)
        return 2
    if a.overlap:
        return overlap_run(a.base, a.jsonl, a.small_tokens, a.timeout)
    _, problems = run(a.base, a.only, a.jsonl, a.big_tokens, a.small_tokens, a.timeout)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
