#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
COG 评审批注 #10/#11 机械验收 · store 行 embedModel/embedDim 标签 + 换模型检出
================================================================================
被测：/home/cx/dptest/plugins/cognition/index.js（真实 apply()，零 LLM、零云端）
嵌入后端：本文件内起的确定性 mock（127.0.0.1:11780）
  mockA  = 768 维，slot = fnv(text) % 768
  mockA2 = 768 维，slot = fnv(text) % 768   ← 与 mockA 数值完全相同（用于「标签才是判据」测试）
  mockB  = 1024 维，slot = fnv(text) % 1024 ← 换模型场景

断言（可机械验证，对应登记条目 SR-16 / AR-07 / SR-032）：
  T1 新写入行含 embedModel + embedDim 两字段，且值 = 当时 config.embedModel / 向量维度
  T2 config 换模型（mockA→mockB）后读侧：skip reason = model_mismatch，且不注入
  T3 存量无标签行（有 vec、无 embedModel）→ 明确视为不可比并 skip，不得误判为可比
  T4 同模型对照（守卫不误伤正常路径）→ 正常 inject
  T5 同模型换维度（embedDim 与查询向量维度不符）→ skip reason = model_mismatch (dim_diff)
  T6 写侧「新者胜」合并：跨 embedModel 不得 stale 旧条（即使 cos = 1.0）；同模型仍生效
  T7 真实存量 store（tools/cog-tr2/smoke/home-s1/data/cognition.jsonl）无标签 → 不可比 skip
      （同时纠正批注 #10 的「全机无 cognition.jsonl」表述）

退出码：全 PASS = 0；任一 FAIL = 1
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 11780
PLUGIN = "/home/cx/dptest/plugins/cognition/index.js"
HARNESS = "/home/cx/dptest/tools/cog-tr2/mech/model-label-harness.mjs"
LEGACY_STORE = "/home/cx/dptest/tools/cog-tr2/smoke/home-s1/data/cognition.jsonl"

MODELS = {"mockA": 768, "mockA2": 768, "mockB": 1024}


def fnv(s: str) -> int:
    h = 2166136261
    for ch in s:
        h ^= ord(ch)
        h = (h * 16777619) & 0xFFFFFFFF
    return h


def vec(model: str, text: str):
    dim = MODELS[model]
    v = [0.0] * dim
    v[fnv(text) % dim] = 1.0
    return v


class EmbedHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        if not self.path.startswith("/api/embed"):
            self.send_response(404)
            self.end_headers()
            return
        n = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(n)
        try:
            data = json.loads(body)
        except Exception:
            data = {}
        model = data.get("model", "mockA")
        if model not in MODELS:
            self.send_response(400)
            self.end_headers()
            self.wfile.write(b'{"error":"unknown mock model"}')
            return
        inp = data.get("input") or []
        if isinstance(inp, str):
            inp = [inp]
        emb = [vec(model, t) for t in inp]
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"embeddings": emb}).encode())

    def log_message(self, *a):
        pass


def base_cfg(store_path, trace_dir, model):
    return {
        "enabled": True,
        "injectBudgetTokens": 4096,
        "budgetProfile": "baseline",
        "topK": 4,
        "scoreThreshold": 0.7,
        "embedEndpoint": "http://127.0.0.1:%d" % PORT,
        "embedModel": model,
        "retrieveTimeoutMs": 200,
        "evictionPolicy": {"highWater": 64, "lowWater": 48, "quoteBoost": 0.3, "boostHalfLifeH": 6},
        "storePath": store_path,
        "tracePath": trace_dir,
    }


def run_scenario(scenario, cfg, extra=None):
    d = tempfile.mkdtemp(prefix="cog-model-label-")
    cfgp = os.path.join(d, "cfg.json")
    extrap = os.path.join(d, "extra.json")
    with open(cfgp, "w", encoding="utf-8") as f:
        json.dump(cfg, f)
    with open(extrap, "w", encoding="utf-8") as f:
        json.dump(extra or {}, f)
    p = subprocess.run(
        ["node", HARNESS, scenario, cfgp, extrap],
        capture_output=True, text=True, timeout=60,
    )
    if p.returncode != 0:
        raise RuntimeError("harness exit %d: %s" % (p.returncode, p.stderr[-500:]))
    out = json.loads(p.stdout)
    out["_dir"] = d
    return out


def trace_lines(d):
    tdir = os.path.join(d, "logs", "cognition")
    if not os.path.isdir(tdir):
        return []
    lines = []
    for fn in sorted(os.listdir(tdir)):
        with open(os.path.join(tdir, fn), encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if ln:
                    lines.append(json.loads(ln))
    return lines


def store_rows(path):
    if not os.path.exists(path):
        return []
    rows = []
    with open(path, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if ln:
                rows.append(json.loads(ln))
    return rows


def seed_store(path, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def put_row(text, model, dim, qvec_text=None):
    v = vec(model, qvec_text) if qvec_text else vec(model, text)
    return {
        "op": "put",
        "eventId": "seed-%s" % fnv(text),
        "sessionId": "sess-seed",
        "stepId": "1",
        "text": text,
        "hash": "%040x" % fnv(text),
        "importance": 0.9,
        "createdAt": "2026-10-06T00:00:00.000Z",
        "state": "active",
        "locked": False,
        "origin": "user",
        "agentId": "chenxiaojiu",
        "vec": v,
        "embedModel": model,
        "embedDim": dim,
        "lastQuote": None,
    }


def legacy_row(text, dim, qvec_text):
    # 无标签行：向量与 query 向量完全一致（若被当作可比 → cos=1.0 必然命中）
    r = put_row(text, "mockA", dim, qvec_text)
    del r["embedModel"]
    del r["embedDim"]
    return r


def put_row_real(text, model, vec):
    return {
        "op": "put",
        "eventId": "seed-real-%s" % fnv(text),
        "sessionId": "sess-seed",
        "stepId": "1",
        "text": text,
        "hash": "%040x" % fnv(text),
        "importance": 0.9,
        "createdAt": "2026-10-06T00:00:00.000Z",
        "state": "active",
        "locked": False,
        "origin": "user",
        "agentId": "chenxiaojiu",
        "vec": vec,
        "embedModel": model,
        "embedDim": len(vec),
        "lastQuote": None,
    }


def ollama_available():
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/version", timeout=6) as r:
            return r.status == 200
    except Exception:
        return False


def real_embed(model, text):
    body = json.dumps({"model": model, "input": [text]}).encode()
    req = urllib.request.Request("http://127.0.0.1:11434/api/embed", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=40) as r:
        emb = json.loads(r.read())["embeddings"]
    return emb[0]


def main():
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), EmbedHandler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    time.sleep(0.2)

    PASS = 0
    FAIL = 0
    results = []

    def check(tid, desc, cond, detail=""):
        nonlocal PASS, FAIL
        ok = bool(cond)
        PASS += 1 if ok else 0
        FAIL += 0 if ok else 1
        results.append({"id": tid, "desc": desc, "ok": ok, "detail": str(detail)})
        print(("  PASS  " if ok else "  FAIL  ") + tid + "  " + desc + ("  [" + str(detail) + "]" if detail != "" else ""))

    print("=== COG 批注 #10/#11 · embedModel/embedDim 标签机械验收 ===")
    print("plugin: %s" % PLUGIN)

    # ---- T1 写侧标签 ----
    fact = "COG 标签测试事实：本机 mock 嵌入服务端口是 11780，模型名为 mockA。"
    d1 = tempfile.mkdtemp(prefix="cog-ml-t1-")
    store1 = os.path.join(d1, "store.jsonl")
    r = run_scenario("write", base_cfg(store1, os.path.join(d1, "logs", "cognition"), "mockA"), {"query": fact})
    puts = [x for x in store_rows(store1) if x.get("op") == "put"]
    check("T1a", "写侧产生 put 行（写路径未因改动破坏）", len(puts) >= 1, "puts=%d" % len(puts))
    labeled = [x for x in puts if "embedModel" in x and "embedDim" in x]
    check("T1b", "新写入行含 embedModel + embedDim 两字段", len(puts) >= 1 and len(labeled) == len(puts),
          "labeled=%d/%d" % (len(labeled), len(puts)))
    check("T1c", "embedModel 值 = 当时 config.embedModel", all(x["embedModel"] == "mockA" for x in labeled),
          sorted({x["embedModel"] for x in labeled}))
    check("T1d", "embedDim 值 = 向量真实维度", all(x["embedDim"] == len(x["vec"]) and x["embedDim"] == 768 for x in labeled),
          sorted({x["embedDim"] for x in labeled}))

    # ---- T2 换模型 → skip(model_mismatch) ----
    r2 = run_scenario("recall", base_cfg(store1, os.path.join(d1, "logs", "cognition"), "mockB"),
                      {"query": "mock 嵌入服务的端口和模型名分别是什么？"})
    tr = trace_lines(d1)
    skips = [x for x in tr if x.get("event") == "skip" and x.get("reason") == "model_mismatch"]
    injects = [x for x in tr if x.get("event") == "inject"]
    check("T2a", "换模型后读侧产生 skip reason=model_mismatch", len(skips) >= 1,
          json.dumps(skips[-1], ensure_ascii=False) if skips else "无该事件")
    check("T2b", "换模型后不注入（inject 计数 = 0）", len(injects) == 0, "injects=%d" % len(injects))
    check("T2c", "决策消息未被改写（无注入块）", not r2["injected"], "msgCount=%d" % r2["msgCount"])
    check("T2d", "skip 留痕含不可比计数（model_diff）", skips and skips[-1].get("skipped", {}).get("model_diff", 0) >= 1,
          json.dumps(skips[-1].get("skipped") if skips else {}, ensure_ascii=False))

    # ---- T3 存量无标签行 → 不可比 skip ----
    d3 = tempfile.mkdtemp(prefix="cog-ml-t3-")
    store3 = os.path.join(d3, "store.jsonl")
    q3 = "请基于既往事实回答：嵌入服务端口是多少？"
    seed_store(store3, [legacy_row("事实甲：嵌入服务在 11780 端口。", 768, q3),
                        legacy_row("事实乙：mockA 是 768 维嵌入模型。", 768, q3)])
    # 无标签行即使向量与 query 完全相同（cos=1.0）也不得注入
    r3 = run_scenario("recall", base_cfg(store3, os.path.join(d3, "logs", "cognition"), "mockA"), {"query": q3})
    tr3 = trace_lines(d3)
    skips3 = [x for x in tr3 if x.get("event") == "skip" and x.get("reason") == "model_mismatch"]
    check("T3a", "无标签存量行不被误判为可比：skip reason=model_mismatch", len(skips3) >= 1,
          json.dumps(skips3[-1], ensure_ascii=False) if skips3 else "无该事件")
    check("T3b", "无标签行计数归入 unlabeled", skips3 and skips3[-1].get("skipped", {}).get("unlabeled", 0) == 2,
          json.dumps(skips3[-1].get("skipped") if skips3 else {}, ensure_ascii=False))
    check("T3c", "无标签行不注入（即使向量与 query 完全一致）", not r3["injected"] and not any(x["event"] == "inject" for x in tr3),
          "injected=%s" % r3["injected"])

    # ---- T4 同模型对照：守卫不误伤 ----
    d4 = tempfile.mkdtemp(prefix="cog-ml-t4-")
    store4 = os.path.join(d4, "store.jsonl")
    q4 = "请基于既往事实回答：嵌入服务端口是多少？"
    seed_store(store4, [put_row("事实甲：嵌入服务在 11780 端口。", "mockA", 768, q4),
                        put_row("事实乙：mockA 是 768 维嵌入模型。", "mockA", 768, q4)])
    r4 = run_scenario("recall", base_cfg(store4, os.path.join(d4, "logs", "cognition"), "mockA"), {"query": q4})
    tr4 = trace_lines(d4)
    inj4 = [x for x in tr4 if x.get("event") == "inject"]
    check("T4a", "同模型同维度 → 正常召回并注入（对照组）", len(inj4) >= 1 and r4["injected"],
          "injects=%d msgCount=%d" % (len(inj4), r4["msgCount"]))
    check("T4b", "无 model_mismatch skip（对照组不误报）", not any(x.get("reason") == "model_mismatch" for x in tr4),
          "mismatch=%d" % sum(1 for x in tr4 if x.get("reason") == "model_mismatch"))

    # ---- T5 同模型换维度 ----
    d5 = tempfile.mkdtemp(prefix="cog-ml-t5-")
    store5 = os.path.join(d5, "store.jsonl")
    q5 = "请基于既往事实回答：嵌入服务端口是多少？"
    seed_store(store5, [put_row("事实丙：旧 store 用的是 1024 维向量。", "mockA", 1024, q5)])
    r5 = run_scenario("recall", base_cfg(store5, os.path.join(d5, "logs", "cognition"), "mockA"), {"query": q5})
    tr5 = trace_lines(d5)
    skips5 = [x for x in tr5 if x.get("event") == "skip" and x.get("reason") == "model_mismatch"]
    check("T5a", "同模型但维度不符 → skip reason=model_mismatch", len(skips5) >= 1,
          json.dumps(skips5[-1], ensure_ascii=False) if skips5 else "无该事件")
    check("T5b", "计数归入 dim_diff", skips5 and skips5[-1].get("skipped", {}).get("dim_diff", 0) == 1,
          json.dumps(skips5[-1].get("skipped") if skips5 else {}, ensure_ascii=False))
    check("T5c", "维度不符不注入", not r5["injected"], "injected=%s" % r5["injected"])

    # ---- T6 写侧合并标签守卫 ----
    d6 = tempfile.mkdtemp(prefix="cog-ml-t6-")
    store6 = os.path.join(d6, "store.jsonl")
    vecA = vec("mockA", "shared-key")      # 768, slot X
    vecB = vec("mockA2", "shared-key")     # 768, 与 vecA 数值完全相同（跨模型「假可比」）
    vecC = vec("mockA2", "shared-key")     # 同 vecB
    r6 = run_scenario("mergeguard", base_cfg(store6, os.path.join(d6, "logs", "cognition"), "mockA2"),
                      {"vecA": vecA, "vecB": vecB, "vecC": vecC})
    check("T6a", "跨模型向量数值相同（cos=1.0）——前提成立", abs(r6["cosCross"] - 1.0) < 1e-9, "cos=%s" % r6["cosCross"])
    check("T6b", "无标签存量行不被新行 stale（不可比 → 不合并）", r6["r1"].get("superseded", []) == [] and r6["activeAfterR1"] == 2,
          "superseded=%s activeAfterR1=%d" % (r6["r1"].get("superseded"), r6["activeAfterR1"]))
    check("T6c", "跨 embedModel 不得 stale 旧条（即使 cos=1.0）", r6["r2"].get("superseded", []) == [] and len(r6["activeAfterR2"]) == 3,
          "superseded=%s activeAfterR2=%d" % (r6["r2"].get("superseded"), len(r6["activeAfterR2"])))
    check("T6d", "同 embedModel 仍执行新者胜（对照）", len(r6["r3"].get("superseded", [])) == 1,
          "superseded=%s" % r6["r3"].get("superseded"))
    check("T6e", "合并后 active = 3（legacy/mockA/mockA2 并存，无静默淘汰）", len(r6["activeFinal"]) == 3, "activeFinal=%d" % len(r6["activeFinal"]))

    # ---- T7 真实存量 store ----
    if os.path.exists(LEGACY_STORE):
        d7 = tempfile.mkdtemp(prefix="cog-ml-t7-")
        store7 = os.path.join(d7, "store.jsonl")
        with open(LEGACY_STORE, encoding="utf-8") as f, open(store7, "w", encoding="utf-8") as g:
            g.write(f.read())
        rows7 = store_rows(store7)
        unlabeled7 = [x for x in rows7 if x.get("op") == "put" and "embedModel" not in x]
        q7 = "本机嵌入服务端口是什么？"
        r7 = run_scenario("recall", base_cfg(store7, os.path.join(d7, "logs", "cognition"), "mockA"), {"query": q7})
        tr7 = trace_lines(d7)
        skips7 = [x for x in tr7 if x.get("event") == "skip" and x.get("reason") == "model_mismatch"]
        check("T7a", "真实存量 store 存在（纠正「全机无 cognition.jsonl」）", len(rows7) > 0,
              "rows=%d path=%s" % (len(rows7), LEGACY_STORE))
        check("T7b", "真实存量行无 embedModel/embedDim 标签（正是 #10 指出的缺口）", len(unlabeled7) > 0,
              "unlabeled=%d/%d" % (len(unlabeled7), len(rows7)))
        check("T7c", "真实存量行被判为不可比并 skip(model_mismatch)，不注入", len(skips7) >= 1 and not r7["injected"],
              json.dumps(skips7[-1], ensure_ascii=False) if skips7 else "无该事件")
    else:
        check("T7a", "真实存量 store 存在", False, "缺失: %s" % LEGACY_STORE)

    # ---- R 段：真模型复测（OLLAMA 11434 / bge-m3，若可用；不依赖 mock） ----
    if ollama_available():
        def real_cfg(store, trace_dir, model):
            c = base_cfg(store, trace_dir, model)
            c["embedEndpoint"] = "http://127.0.0.1:11434"
            c["retrieveTimeoutMs"] = 1500  # 真嵌入首调用可能 >200ms；标签契约与时延门禁无关
            return c

        dR = tempfile.mkdtemp(prefix="cog-ml-real-")
        storeR = os.path.join(dR, "store.jsonl")
        factR = "真模型复测事实：本机生产嵌入模型是 bge-m3，嵌入端点是 127.0.0.1:11434。"
        run_scenario("write", real_cfg(storeR, os.path.join(dR, "logs", "cognition"), "bge-m3"), {"query": factR})
        putsR = [x for x in store_rows(storeR) if x.get("op") == "put"]
        check("R1a", "真模型（bge-m3）写入行带 embedModel + embedDim", len(putsR) >= 1 and all("embedModel" in x and "embedDim" in x for x in putsR),
              "puts=%d" % len(putsR))
        check("R1b", "embedDim = 真实向量维度（bge-m3 实测）", putsR and all(x["embedDim"] == len(x["vec"]) for x in putsR),
              sorted({x["embedDim"] for x in putsR}))

        # R2：把真实存量 store 行「补标签为 nomic-embed-text」（模拟 TR2 时代 store），当前 config = bge-m3 → 检出不可比
        dR2 = tempfile.mkdtemp(prefix="cog-ml-real2-")
        storeR2 = os.path.join(dR2, "store.jsonl")
        rows = []
        for x in store_rows(LEGACY_STORE):
            if x.get("op") == "put" and x.get("vec"):
                x["embedModel"] = "nomic-embed-text"
                x["embedDim"] = len(x["vec"])
                rows.append(x)
        seed_store(storeR2, rows)
        rR2 = run_scenario("recall", real_cfg(storeR2, os.path.join(dR2, "logs", "cognition"), "bge-m3"),
                           {"query": "本机嵌入服务端口是什么？"})
        trR2 = trace_lines(dR2)
        skipsR2 = [x for x in trR2 if x.get("event") == "skip" and x.get("reason") == "model_mismatch"]
        check("R2a", "真模型换型（nomic→bge-m3）→ skip reason=model_mismatch", len(skipsR2) >= 1,
              json.dumps(skipsR2[-1], ensure_ascii=False) if skipsR2 else "无该事件")
        check("R2b", "换型后不注入（真嵌入路径）", not rR2["injected"] and not any(x["event"] == "inject" for x in trR2),
              "injected=%s" % rR2["injected"])

        # R3：真模型同型对照 → 正常注入
        dR3 = tempfile.mkdtemp(prefix="cog-ml-real3-")
        storeR3 = os.path.join(dR3, "store.jsonl")
        qR3 = "请基于既往事实回答：嵌入服务端口是多少？"
        qvec3 = real_embed("bge-m3", qR3)
        seed_store(storeR3, [put_row_real("事实甲：嵌入服务在 11434 端口。", "bge-m3", qvec3),
                             put_row_real("事实乙：bge-m3 是 1024 维嵌入模型。", "bge-m3", qvec3)])
        rR3 = run_scenario("recall", real_cfg(storeR3, os.path.join(dR3, "logs", "cognition"), "bge-m3"), {"query": qR3})
        trR3 = trace_lines(dR3)
        injR3 = [x for x in trR3 if x.get("event") == "inject"]
        check("R3a", "真模型同 embedModel → 正常召回并注入（对照）", len(injR3) >= 1 and rR3["injected"],
              "injects=%d" % len(injR3))
    else:
        print("  SKIP  R1–R3  真模型复测：OLLAMA 11434 不可达（mock 段已覆盖机制）")

    print("---")
    print("PASS=%d FAIL=%d" % (PASS, FAIL))
    srv.shutdown()
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
