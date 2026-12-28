#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bench-local-tok-per-sec.py — 本地模型 prefill/decode 实测 + 同期 GPU 功率（TSK-DEL-0824）

为什么要有这件：`config/pricing.json` 的 electricity 四参数曾长期为 null（reason 写着"需实测"），
而"实测"如果没有**命令 + 样本数 + 窗口时刻**，下一个人只能选择信或不信 —— 那在台账上等于没有结论。

口径（三条，都是被真实坑出来的）：
  1) **prefill 与 decode 必须分开测**：同一次 generate 里 prompt_eval 与 eval 是两段不同的硬件行为，
     合成一个"tok/s"没有物理意义，而计费公式 `时间 = 输入/ prefill_速度 + 输出/decode_速度` 需要两者。
  2) **报中位数 + 全样本**，不报"最好那一次"：预热、cache 命中、驱动降频都会让单次偏高。
  3) **功率与速度必须同窗口**：功率取自 decode 期间轮询（同一份负载），
     不与"另一时刻的 idle 功率"混用 —— 一名三量（draw / limit / default_limit）不得混。

用法：
  python3 tools/bench-local-tok-per-sec.py                  # 默认 qwen3.8:27b，各 3 样本
  python3 tools/bench-local-tok-per-sec.py --samples 5 --json
输出：每样本的 raw 计数与时长 + 中位数 + 功率统计 + 窗口时刻（ISO 带时区）。
退出码：0 测到 ｜ 2 不可测（服务/模型不在）｜ 3 测到但样本不足或数据自相矛盾
"""
import argparse
import datetime
import json
import os
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

OLLAMA = "http://127.0.0.1:11434"
LLAMACPP = "http://127.0.0.1:8093"    # 本机 llama.cpp 直服的 27B（-ngl 99）；ollama 有时被它占满显存
FILLER = ("本行用于构造确定性的长输入，不参与任何语义判断。" * 200)


def now_iso():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def pick_backend(force=None):
    """选后端：**优先 llama.cpp**（它直接返回 timings，且常常正是占着显存那一个）。
    两条都探，探不到就 UNJUDGEABLE——**探不到 ≠ 速度是 0**。"""
    cands = []
    if force in (None, "llamacpp"):
        try:
            with urllib.request.urlopen(LLAMACPP + "/health", timeout=5) as r:
                if json.loads(r.read().decode()).get("status") == "ok":
                    cands.append("llamacpp")
        except (urllib.error.URLError, OSError, ValueError):
            pass
    if force in (None, "ollama"):
        try:
            with urllib.request.urlopen(OLLAMA + "/api/tags", timeout=5) as r:
                json.loads(r.read().decode())
            cands.append("ollama")
        except (urllib.error.URLError, OSError, ValueError):
            pass
    return cands[0] if cands else None


def gen_llamacpp(prompt, num_predict, timeout=900):
    body = json.dumps({"model": "local", "messages": [{"role": "user", "content": prompt}],
                       "max_tokens": num_predict, "temperature": 0}).encode()
    req = urllib.request.Request(LLAMACPP + "/v1/chat/completions", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.loads(r.read().decode())
    t = d.get("timings") or {}
    # ★ 键名必须与 ollama 分支完全一致（我第一次写成了 *_ns 后缀 ⇒ rate() 取不到值 ⇒ 误报"不可判"）
    return {"cache_n": t.get("cache_n"),
            "prompt_eval_count": t.get("prompt_n"),
            "prompt_eval_duration": (t.get("prompt_ms") or 0) * 1e6,
            "eval_count": t.get("predicted_n"),
            "eval_duration": (t.get("predicted_ms") or 0) * 1e6,
            "draft_n": t.get("draft_n"), "draft_n_accepted": t.get("draft_n_accepted")}


def gen(model, prompt, num_predict, timeout=600):
    body = json.dumps({"model": model, "prompt": prompt, "stream": False,
                       "options": {"num_predict": num_predict, "temperature": 0}}).encode()
    req = urllib.request.Request(OLLAMA + "/api/generate", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def sample_power(stop_evt, out, interval=0.5):
    """decode 期间轮询 power.draw（同一负载窗口）。空输出 ≠ 没有 GPU，必须计数。"""
    while not stop_evt.is_set():
        try:
            p = subprocess.run(["nvidia-smi", "--query-gpu=power.draw,power.limit,power.default_limit",
                                "--format=csv,noheader,nounits"],
                               capture_output=True, text=True, timeout=5)
            if p.returncode == 0 and p.stdout.strip():
                draw, lim, dlim = [float(x) for x in p.stdout.strip().split(",")[:3]]
                out.append({"draw": draw, "limit": lim, "default_limit": dlim})
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        time.sleep(interval)


def selftest():
    """三阶自证：不要只证明"能算出数"，要证明"缺参数时不许算成 0"。
    ① 夹具四参数齐 ⇒ 正数 + 印公式中间量
    ② 电价缺失（pop）⇒ None 且点名 cny_per_kwh
    ③ 电价被人填成 0 ⇒ **仍须判为缺**（0 元是最会静默溜过去的假绿）
    ★ 电价用 0.6 只是夹具，不是真电价 —— 真电价属外部事实，AG 不得估算。"""
    import copy
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "cb", os.path.join(os.path.dirname(os.path.abspath(__file__)), "cost-baseline.py"))
    cb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cb)
    real = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "config/pricing.json"),
                          encoding="utf-8"))
    tok = {"hit": 0, "miss": 1_000_000, "out": 200_000}
    ok = True

    fx = copy.deepcopy(real)
    fx["models"]["qwen3.8:27b-local"]["electricity"]["cny_per_kwh"] = 0.6
    v, why = cb.electricity(fx, "qwen3.8:27b-local", tok)
    good = v is not None and v > 0
    ok &= good
    print(f"  {'✅' if good else '❌'} ① 四参数齐（电价=0.6 夹具）⇒ 正数 {v}｜{why}")

    mut = copy.deepcopy(real)
    mut["models"]["qwen3.8:27b-local"]["electricity"].pop("cny_per_kwh", None)
    v2, why2 = cb.electricity(mut, "qwen3.8:27b-local", tok)
    good = v2 is None and "cny_per_kwh" in why2
    ok &= good
    print(f"  {'✅' if good else '❌'} ② 删电价 ⇒ None 且点名 cny_per_kwh｜{why2}")

    z = copy.deepcopy(real)
    z["models"]["qwen3.8:27b-local"]["electricity"]["cny_per_kwh"] = 0
    v3, why3 = cb.electricity(z, "qwen3.8:27b-local", tok)
    good = v3 is None and "cny_per_kwh" in why3
    ok &= good
    print(f"  {'✅' if good else '❌'} ③ 电价被填成 0 ⇒ 仍判为缺（不许算成 0 元）｜{why3}")

    v4, why4 = cb.electricity(real, "qwen3.8:27b-local", tok)
    good = v4 is None and "cny_per_kwh" in (why4 or "")
    ok &= good
    print(f"  {'✅' if good else '❌'} ④ 现盘真件（电价仍 null）⇒ 本地钱账 null 并点名｜{why4}")
    print("\n自证：" + ("✅ 全绿" if ok else "❌ 有红"))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="qwen3.8:27b")
    ap.add_argument("--samples", type=int, default=3)
    ap.add_argument("--decode-tokens", type=int, default=256)
    ap.add_argument("--backend", choices=["llamacpp", "ollama"], default=None,
                    help="默认自动：优先 llama.cpp(8093)（直接返回 timings），否则 ollama")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true", help="三阶自证（含 缺参数不许算成0 ）")
    a = ap.parse_args()
    if a.selftest:
        return selftest()

    backend = pick_backend(a.backend)
    if not backend:
        print("UNJUDGEABLE:SERVICE_DOWN 既连不上 llama.cpp(8093) 也连不上 ollama(11434)"
              " ⇒ 不是『没有 GPU』也不是『速度=0』", file=sys.stderr)
        return 2
    if backend == "ollama":
        with urllib.request.urlopen(OLLAMA + "/api/tags", timeout=5) as r:
            names = [m["name"] for m in json.loads(r.read().decode()).get("models", [])]
        if a.model not in names:
            print(f"UNJUDGEABLE:MODEL_MISSING {a.model} 不在本地模型列表 ⇒ 不适用（现有 {len(names)} 个）", file=sys.stderr)
            return 2
    _gen = (lambda pr, np_: gen_llamacpp(pr, np_)) if backend == "llamacpp" else (lambda pr, np_: gen(a.model, pr, np_))

    t_start = now_iso()
    # 预热：第一次含模型加载，单独丢弃（不计入样本）
    _gen("预热", 8)
    pre, dec, pw = [], [], []
    discarded = []
    for i in range(a.samples):
        # ★ 每样本加 unique nonce 前缀：否则 llama.cpp 命中 prompt cache，
        #   `prompt_n` 只剩几个 token，算出来的"prefill 速度"是**读缓存**的速度（我第一次跑就踩了）
        nonce = f"[样本{i} nonce-{int(time.time()*1000)%100000}] "
        r1 = _gen(nonce + FILLER, 8)
        _c, _p = (r1.get("cache_n") or 0), (r1.get("prompt_eval_count") or 0)
        if _p < 100 or _c > 0.1 * (_c + _p):
            discarded.append({"kind": "prefill",
                              "reason": "实测 token 过少，或缓存占比 >10% ⇒ 该样本不代表冷 prefill",
                              "cache_n": _c, "prompt_n": _p})
        pre.append({"cache_n": r1.get("cache_n"),
                    "prompt_eval_count": r1.get("prompt_eval_count"),
                    "prompt_eval_duration_ns": r1.get("prompt_eval_duration"),
                    "load_duration_ns": r1.get("load_duration")})
        stop = threading.Event()
        bag = []
        th = threading.Thread(target=sample_power, args=(stop, bag), daemon=True)
        th.start()
        try:
            r2 = _gen(f"[nonce-{int(time.time()*1000)%100000}] 用一句话说明你在测什么。", a.decode_tokens)
        finally:
            stop.set()
            th.join(timeout=2)
        pw.extend(bag)
        if (r2.get("eval_count") or 0) < 32:   # 早停（命中 EOS）会让样本不具代表性
            discarded.append({"kind": "decode", "reason": "实产 token 不足半数 ⇒ 样本不代表稳态 decode",
                              "eval_count": r2.get("eval_count")})
        dec.append({"draft_n": r2.get("draft_n"), "draft_n_accepted": r2.get("draft_n_accepted"),
                    "eval_count": r2.get("eval_count"),
                    "eval_duration_ns": r2.get("eval_duration"),
                    "prompt_eval_count": r2.get("prompt_eval_count")})
    t_end = now_iso()

    def rate(samples, cnt, dur):
        vals = []
        for s in samples:
            c, d = s.get(cnt) or 0, s.get(dur) or 0
            if c and d:
                vals.append(c / (d / 1e9))
        return vals

    pre_v = rate(pre, "prompt_eval_count", "prompt_eval_duration_ns")
    dec_v = rate(dec, "eval_count", "eval_duration_ns")
    if not pre_v or not dec_v:
        print("UNJUDGEABLE:NO_TIMING ollama 未返回 *_eval_duration ⇒ 本判据不适用（不是速度慢）", file=sys.stderr)
        return 3

    def med(v):
        return round(statistics.median(v), 2) if v else None

    draws = [p["draw"] for p in pw]
    out = {
        "backend": backend,
        "model": a.model if backend == "ollama" else "llama.cpp@8093（服务端 /v1/chat/completions timings）",
        "measured_at": t_end,
        "window": {"start": t_start, "end": t_end},
        "samples": a.samples,
        "discarded_warmup": 1,
        "discarded_samples": discarded,
        "prefill_tokens_per_sec": med(pre_v),
        "decode_tokens_per_sec": med(dec_v),
        "prefill_all": [round(x, 2) for x in pre_v],
        "decode_all": [round(x, 2) for x in dec_v],
        "gpu": ({"power_draw_watts_median": round(statistics.median(draws), 2),
                 "power_draw_watts_min": round(min(draws), 2),
                 "power_draw_watts_max": round(max(draws), 2),
                 "power_limit_watts": pw[0]["limit"], "power_default_limit_watts": pw[0]["default_limit"],
                 "power_samples": len(draws), "power_interval_s": 0.5,
                 "selection_rule": "计费口径取 decode 窗口内的 draw 中位数（与产出 token 同一负载）；"
                                   "power.limit 只作上限参考，不与 draw 混用"}
                if draws else
                {"power_samples": 0, "note": "GPU 功率未取到（nvidia-smi 无输出 ≠ 没有 GPU）；本项留空，不估算"}),
        "source": "tools/bench-local-tok-per-sec.py（本机 ollama /api/generate 服务端计时 + 同期 nvidia-smi 轮询）",
        "repro": f"python3 tools/bench-local-tok-per-sec.py --model {a.model} --samples {a.samples}",
    }
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print(f"model={out['model']}｜窗口 {t_start} → {t_end}｜样本 {a.samples}（另有 1 次预热丢弃）")
        print(f"prefill={out['prefill_tokens_per_sec']} tok/s｜全样本={out['prefill_all']}")
        print(f"decode ={out['decode_tokens_per_sec']} tok/s｜全样本={out['decode_all']}")
        g = out["gpu"]
        if g.get("power_samples"):
            print(f"power.draw 中位数={g['power_draw_watts_median']}W（min {g['power_draw_watts_min']} / max "
                  f"{g['power_draw_watts_max']}，样本 {g['power_samples']}，间隔 {g['power_interval_s']}s）")
            print(f"power.limit={g['power_limit_watts']}W｜default_limit={g['power_default_limit_watts']}W"
                  f" ⇒ 三者差 {round((g['power_limit_watts']/g['power_draw_watts_median']-1)*100,1)}%"
                  f"，**不得混用**：{g['selection_rule']}")
        else:
            print("power.draw 未取到 ⇒ 本项不填（不估算）")
    return 0 if (len(pre_v) >= 2 and len(dec_v) >= 2) else 3


if __name__ == "__main__":
    sys.exit(main())
