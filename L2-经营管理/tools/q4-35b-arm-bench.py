#!/usr/bin/env python3
"""QW4-35B 单臂基准：N 路并发 124K（冷）+ N 路并发复放（测②命中率）。

口径（判据真源 tools/q4-35b-vs-27b-ratio.py 只认这些字段）：
  输出 JSON 必须含 wall_s / per_req[{pt,ct}] / engine_prefill_tok_s —— 其余字段仅供人看。
  · wall_s       = 冷跑 N 路并发总墙钟（4 路同时发起 → 最后一路返回）
  · per_req      = 每条请求的 usage（pt/ct/wall），不做任何估算
  · engine_prefill_tok_s = Σprompt_tokens ÷ Σprompt_ms（引擎 /metrics totals 差值，不是估算）
  · ② 命中率     = 每路把上一轮 content+reasoning 原样回灌，看 usage.prompt_tokens_details.cached_tokens

③ --warm-frac：90% 命中档（业务口径）。先并发灌入语料前 frac 段做"热前缀"，
  再发整段 prompt —— 命中率由 usage.prompt_tokens_details.cached_tokens 实测，不估算。
  用法：--warm-frac 0.90（前缀长度=len(corpus)*frac，同为该 lane 的严格前缀）

用法：
  python3 tools/q4-35b-arm-bench.py --lanes 4 --max-tokens 128 --out /tmp/q4bench/<arm>-4way.json
  python3 tools/q4-35b-arm-bench.py --lanes 4 --warm-frac 0.90 --no-replay --out /tmp/q4bench/hit90-4way.json
  （引擎未起 / 任一路失败 ⇒ rc=1，不打印半截 JSON 当成绩）
"""
import argparse, json, os, sys, threading, time, urllib.request

KS = ("requests", "prompt_tokens", "reused", "output_tokens", "prompt_ms", "decode_ms",
      "drafts_offered", "drafts_accepted")


def get_json(url, timeout=5):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.load(r)


def post(url, model, msgs, max_tokens, timeout):
    body = json.dumps({"model": model, "messages": msgs, "max_tokens": max_tokens,
                       "temperature": 0, "stream": False}).encode()
    req = urllib.request.Request(url + "/v1/chat/completions", data=body,
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.load(r)
    wall = time.time() - t0
    ch = d["choices"][0]
    m = ch.get("message") or {}
    u = d.get("usage") or {}
    return {
        "wall": round(wall, 2),
        "pt": u.get("prompt_tokens"),
        "ct": u.get("completion_tokens"),
        "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens"),
        "fin": ch.get("finish_reason"),
        "content": m.get("content") or "",
        "reasoning": m.get("reasoning_content") or m.get("reasoning") or "",
    }


def lane_msgs(lane, corpus):
    head = f"[LANE {lane}] 这是第 {lane} 号实验线的专属语料，编号 {lane * 7919}。\n"
    return [{"role": "system", "content": f"你是第{lane}号运维助手。"},
            {"role": "user", "content": head + corpus + "\n请只回答一行：编号是多少？"}]


def fan(url, model, jobs, max_tokens, timeout):
    """jobs: list of (lane, msgs)。并发发起，返回 {lane: result|None}，附带总墙钟。"""
    out = {}
    t0 = time.time()

    def work(lane, msgs):
        try:
            out[lane] = post(url, model, msgs, max_tokens, timeout)
        except Exception as e:  # noqa: BLE001 —— 失败必须显形，不能替换成成绩
            out[lane] = {"err": f"{type(e).__name__}: {e}"}

    th = [threading.Thread(target=work, args=j) for j in jobs]
    for t in th:
        t.start()
    for t in th:
        t.join()
    return out, round(time.time() - t0, 2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8123")
    ap.add_argument("--model", default="q4")
    ap.add_argument("--corpus", default="/tmp/q4bench/long126k.txt")
    ap.add_argument("--lanes", type=int, default=4)
    ap.add_argument("--max-tokens", type=int, default=128)
    ap.add_argument("--timeout", type=int, default=2400)
    ap.add_argument("--warm-frac", type=float, default=0.0,
                    help=">0 时先灌热前缀（占语料 frac），再测命中态；命中率取 usage 实测")
    ap.add_argument("--no-replay", action="store_true", help="跳过 ② 复放相位")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    if not os.path.exists(a.corpus):
        print(f"FATAL: 语料不存在 {a.corpus}", file=sys.stderr)
        return 2
    corpus = open(a.corpus, encoding="utf-8", errors="ignore").read()
    m0 = get_json(a.url + "/metrics")
    jobs = [(k + 1, lane_msgs(k + 1, corpus)) for k in range(a.lanes)]

    warm = None
    if a.warm_frac > 0.0:
        k = int(len(corpus) * a.warm_frac)
        warm_jobs = []
        for lane, msgs in jobs:
            head = f"[LANE {lane}] 这是第 {lane} 号实验线的专属语料，编号 {lane * 7919}。\n"
            warm_jobs.append((lane, [msgs[0], {"role": "user", "content": head + corpus[:k]}]))
        mw0 = get_json(a.url + "/metrics")
        wr, warm_wall = fan(a.url, a.model, warm_jobs, 1, a.timeout)
        mw1 = get_json(a.url + "/metrics")
        wd = {k2: mw1["totals"][k2] - mw0["totals"][k2] for k2 in KS}
        werrs = [f"lane{l}: {r['err']}" for l, r in wr.items() if "err" in r]
        if werrs:
            print("FATAL: 热前缀相位有车道失败 ⇒ 本臂不算成绩\n" + "\n".join(werrs), file=sys.stderr)
            return 1
        warm = {"chars": k, "wall_s": warm_wall,
                "prompt_tokens": wd["prompt_tokens"],
                "per_req": sorted(({"lane": l, "wall": r["wall"], "pt": r["pt"]} for l, r in wr.items()),
                                  key=lambda x: x["lane"])}

    cold, wall = fan(a.url, a.model, jobs, a.max_tokens, a.timeout)
    m1 = get_json(a.url + "/metrics")
    dtot = {k: m1["totals"][k] - m0["totals"][k] for k in KS}

    errs = [f"lane{l}: {r['err']}" for l, r in cold.items() if "err" in r]
    if errs:
        print("FATAL: 冷跑有车道失败 ⇒ 本臂不算成绩\n" + "\n".join(errs), file=sys.stderr)
        return 1

    cold_hits = {}
    for lane, r in cold.items():
        if "err" in r or not r.get("pt"):
            cold_hits[lane] = None
        else:
            cold_hits[lane] = round(100.0 * (r.get("cached") or 0) / r["pt"], 2)

    # ② 复放：每路把自己上一轮的 content+reasoning 原样回灌（不重排、不裁剪）
    if a.no_replay:
        per_req = sorted(({"lane": l, "wall": r["wall"], "pt": r["pt"], "ct": r["ct"],
                           "cached": r["cached"], "fin": r["fin"]} for l, r in cold.items()),
                         key=lambda x: x["lane"])
        res = {
            "arm": os.path.basename(a.out or "stdout"), "lanes": a.lanes, "wall_s": wall,
            "warm": warm, "cold_hit_pct": cold_hits,
            "cold_hit_avg": round(sum(v for v in cold_hits.values() if v is not None) / max(1, len(cold_hits)), 2),
            "per_req": per_req, "totals_delta": dtot,
            "engine_prefill_tok_s": round(dtot["prompt_tokens"] / max(1e-9, dtot["prompt_ms"] / 1000), 1),
            "engine_decode_tok_s": round(dtot["output_tokens"] / max(1e-9, dtot["decode_ms"] / 1000), 2),
            "aggregate_tok_s": round((dtot["prompt_tokens"] + dtot["output_tokens"]) / max(1e-9, wall), 1),
            "reused": dtot["reused"], "replay": None,
            "slots": (m1.get("live") or {}).get("slots"),
        }
        txt = json.dumps(res, ensure_ascii=False, indent=1)
        if a.out:
            with open(a.out, "w", encoding="utf-8") as f:
                f.write(txt + "\n")
        print(txt)
        return 0

    replay_jobs = []
    for lane, msgs in jobs:
        r1 = cold[lane]
        replay_jobs.append((lane, msgs + [
            {"role": "assistant", "content": r1["content"], "reasoning_content": r1["reasoning"]},
            {"role": "user", "content": "好，第二多的是什么？"}]))
    m2 = get_json(a.url + "/metrics")
    rep, rep_wall = fan(a.url, a.model, replay_jobs, a.max_tokens, a.timeout)
    m3 = get_json(a.url + "/metrics")
    rd = {k: m3["totals"][k] - m2["totals"][k] for k in KS}

    hits = {}
    for lane, r in rep.items():
        if "err" in r or not r.get("pt"):
            hits[lane] = None
        else:
            hits[lane] = round(100.0 * (r.get("cached") or 0) / r["pt"], 2)

    per_req = sorted(({"lane": l, "wall": r["wall"], "pt": r["pt"], "ct": r["ct"],
                       "cached": r["cached"], "fin": r["fin"]} for l, r in cold.items()),
                     key=lambda x: x["lane"])
    res = {
        "arm": os.path.basename(a.out or "stdout"),
        "lanes": a.lanes,
        "wall_s": wall,
        "per_req": per_req,
        "totals_delta": dtot,
        "engine_prefill_tok_s": round(dtot["prompt_tokens"] / max(1e-9, dtot["prompt_ms"] / 1000), 1),
        "engine_decode_tok_s": round(dtot["output_tokens"] / max(1e-9, dtot["decode_ms"] / 1000), 2),
        "aggregate_tok_s": round((dtot["prompt_tokens"] + dtot["output_tokens"]) / max(1e-9, wall), 1),
        "replay": {"wall_s": rep_wall, "hit_pct": hits,
                   "hit_all": sum(1 for v in hits.values() if v and v > 90.0),
                   "prompt_tokens": rd["prompt_tokens"], "reused": rd["reused"]},
        "warm": warm, "cold_hit_pct": cold_hits,
        "slots": (m1.get("live") or {}).get("slots"),
    }
    txt = json.dumps(res, ensure_ascii=False, indent=1)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(txt + "\n")
    print(txt)
    return 0


if __name__ == "__main__":
    sys.exit(main())
