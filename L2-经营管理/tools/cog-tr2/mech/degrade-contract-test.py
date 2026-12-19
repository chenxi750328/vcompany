#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
COG 评审批注 #5 降级契约机械验收 · docs/cog/DEGRADE-CONTRACT.md §3 A1–A4
==========================================================================
被测：/home/cx/dptest/plugins/cognition/index.js（真实 apply()，零 LLM、零云端）
      /home/cx/dptest/config/cognition.json（新增两键 noHitHintThreshold / noHitHintEnabled）
嵌入后端：本文件内起的确定性 mock（127.0.0.1:11781，512 维 bag-of-words）
  → 同词集 cos=1；部分重叠按词频；完全不重叠 cos=0（可复算，无随机）

断言（逐条对应契约 §3）：
  A0  config/cognition.json 含 noHitHintThreshold=3 / noHitHintEnabled=true；
     插件 BUILTIN 兜底同样含两键（缺配置时不炸）
  A1  连续 3 次 no_hit → logs/cognition/degrade.jsonl 出现 hint 行
      （嵌套 recall.consecutiveNoHit>=3 且 recall.hint 非空；同时跑契约 §3 字面 jq）
  A2  命中后计数归零（_internal.degradeState.consecutiveNoHit == 0；
      命中后再 2 次 no_hit 不再新增 degrade 行）
  A3  降级不阻塞宿主步（INV-5 fail-closed：每个宿主步返回 kind=enter 且 messages 非空；
      no_hit 步不注入任何 [COG 块）
  A4  noHitHintEnabled=false → 5 次 no_hit 后 degrade.jsonl 不存在 / 行数 0
  A5  阈值可配置：noHitHintThreshold=2 → 第 2 次 no_hit 即写 hint（第 1 次不写）

退出码：全 PASS = 0；任一 FAIL = 1
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 11781
DIM = 512
PLUGIN = "/home/cx/dptest/plugins/cognition/index.js"
CONFIG = "/home/cx/dptest/config/cognition.json"
CONTRACT = "/home/cx/dptest/docs/cog/DEGRADE-CONTRACT.md"

HARNESS_JS = r"""
import { readFileSync } from 'node:fs';
const PLUGIN = '/home/cx/dptest/plugins/cognition/index.js';
const mod = await import(PLUGIN);
const cfgPath = process.argv[2];
const steps = JSON.parse(readFileSync(process.argv[3], 'utf8'));
process.env.COG_CONFIG = cfgPath;

const hooks = {};
const logs = [];
const ctx = {
  logger: () => ({
    info: (m) => logs.push('info: ' + m),
    warn: (m) => logs.push('warn: ' + m),
    error: (m) => logs.push('error: ' + m),
    debug: () => {},
  }),
  on: (ev, h) => { hooks[ev] = h; },
};
mod.apply(ctx);

const out = { steps: [] };
for (const s of steps) {
  const messages = [
    { id: 'u-' + s.session + '-' + s.step, role: 'user', content: [{ type: 'text', text: s.query }] },
  ];
  const dec = { kind: 'enter', messages };
  const payload = { agent: { session: { id: s.session }, identity: { id: 'chenxiaojiu' } }, step: s.step };
  if (!hooks['agent/pre-step']) { console.error('no agent/pre-step hook'); process.exit(2); }
  const res = await hooks['agent/pre-step'](payload, async () => dec);
  out.steps.push({
    step: s.step,
    kind: res && res.kind,
    msgCount: res && res.messages ? res.messages.length : 0,
    injected: !!(res && res.messages && res.messages.some((m) => m.source && String(m.source.kind).startsWith('plugin:cognition'))),
    cogBlock: !!(res && res.messages && JSON.stringify(res.messages).includes('[COG')),
    consecutiveNoHit: mod._internal.degradeState.consecutiveNoHit,
  });
}
out.logs = logs;
out.degradeFile = mod._internal.degradeFile(JSON.parse(readFileSync(cfgPath, 'utf8')));
console.log(JSON.stringify(out));
"""


def fnv(s: str) -> int:
    h = 2166136261
    for ch in s:
        h ^= ord(ch)
        h = (h * 16777619) & 0xFFFFFFFF
    return h


def words(text: str):
    return re.findall(r"[0-9a-zA-Z\u4e00-\u9fff]+", str(text).lower())


def vec(text: str):
    v = [0.0] * DIM
    for w in words(text):
        v[fnv(w) % DIM] += 1.0
    return v


class EmbedHandler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # 静默
        pass

    def do_POST(self):
        if not self.path.startswith("/api/embed"):
            self.send_response(404)
            self.end_headers()
            return
        n = int(self.headers.get("Content-Length", 0))
        try:
            data = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            data = {}
        inp = data.get("input") or []
        if isinstance(inp, str):
            inp = [inp]
        emb = [vec(t) for t in inp]
        body = json.dumps({"model": data.get("model", "mockDegrad"), "embeddings": emb}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(x * x for x in b) ** 0.5
    return dot / (na * nb) if na and nb else 0.0


PASS, FAIL = 0, 0
ROWS = []


def check(aid, desc, cond, detail=""):
    global PASS, FAIL
    ok = bool(cond)
    PASS += 1 if ok else 0
    FAIL += 0 if ok else 1
    ROWS.append((aid, desc, ok, detail))
    print(("  PASS  " if ok else "  FAIL  ") + aid + "  " + desc + ("  [" + str(detail) + "]" if detail != "" else ""))


def write_cfg(dir_, over):
    cfg = {
        "enabled": True,
        "injectBudgetTokens": 4096,
        "budgetProfile": "baseline",
        "topK": 4,
        "scoreThreshold": 0.65,
        "embedEndpoint": "http://127.0.0.1:%d" % PORT,
        "embedModel": "mockDegrad",
        "retrieveTimeoutMs": 200,
        "evictionPolicy": {"highWater": 64, "lowWater": 48, "quoteBoost": 0.3, "boostHalfLifeH": 6},
        "storePath": dir_ + "/store.jsonl",
        "tracePath": dir_ + "/logs/cognition",
        "noHitHintThreshold": 3,
        "noHitHintEnabled": True,
    }
    cfg.update(over or {})
    p = dir_ + "/cfg.json"
    with open(p, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    return p


def run_scenario(name, over, steps):
    d = tempfile.mkdtemp(prefix="cog-degrade-" + name + "-")
    cfgp = write_cfg(d, over)
    hstep = d + "/harness.mjs"
    with open(hstep, "w", encoding="utf-8") as f:
        f.write(HARNESS_JS)
    sp = d + "/steps.json"
    with open(sp, "w", encoding="utf-8") as f:
        json.dump(steps, f)
    r = subprocess.run(["node", hstep, cfgp, sp], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        return {"error": "node exit %d: %s" % (r.returncode, r.stderr[-500:]), "dir": d}
    return json.loads(r.stdout), d


def degrade_lines(d):
    f = d + "/logs/cognition/degrade.jsonl"
    if not os.path.exists(f):
        return []
    return [json.loads(l) for l in open(f, encoding="utf-8").read().splitlines() if l.strip()]


def main():
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), EmbedHandler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()

    print("=== COG 批注 #5 降级契约机械验收（A1–A4 + A0/A5） ===")
    print("被测插件: %s" % PLUGIN)
    print("嵌入 mock: 127.0.0.1:%d (512 维 bag-of-words, 确定性)" % PORT)
    print()

    # ---- A0 配置键 ----
    cfg = json.load(open(CONFIG, encoding="utf-8"))
    check("A0-1", "config/cognition.json 含 noHitHintThreshold 且默认 3",
          "noHitHintThreshold" in cfg and cfg["noHitHintThreshold"] == 3, cfg.get("noHitHintThreshold"))
    check("A0-2", "config/cognition.json 含 noHitHintEnabled 且默认 true",
          "noHitHintEnabled" in cfg and cfg["noHitHintEnabled"] is True, cfg.get("noHitHintEnabled"))
    src = open(PLUGIN, encoding="utf-8").read()
    check("A0-3", "插件 BUILTIN 兜底含两键（缺配置不炸）",
          "noHitHintThreshold: 3" in src and "noHitHintEnabled: true" in src)
    check("A0-4", "插件不注入/不阻塞：降级写文件走 try/catch（fail-closed）",
          "degrade 写失败（不阻断宿主步）" in src)

    # ---- A1 连续 3 次 no_hit → hint 行 ----
    q1 = "甲组探针：本机时钟漂移 0.003 秒。"
    q2 = "乙组探针：仓库磁盘剩余 612 GB。"
    q3 = "丙组探针：网络链路抖动 12 毫秒。"
    res, d = run_scenario("a1", {}, [
        {"session": "s-a1", "step": 1, "query": q1},
        {"session": "s-a1", "step": 2, "query": q2},
        {"session": "s-a1", "step": 3, "query": q3},
    ])
    if "error" in res:
        check("A1", "连续 3 次 no_hit 后 degrade.jsonl 出现 hint 行", False, res["error"])
    else:
        lines = degrade_lines(d)
        hit = [l for l in lines if (l.get("recall") or {}).get("consecutiveNoHit", 0) >= 3 and (l.get("recall") or {}).get("hint")]
        check("A1-1", "连续 3 次 no_hit → degrade.jsonl 出现 recall.consecutiveNoHit>=3 且 hint 非空",
              len(hit) >= 1, "行数=%d 计数序列=%s" % (len(lines), [l.get("consecutiveNoHit") for l in lines]))
        check("A1-2", "计数逐步递增 1→2→3（进程内 streak）",
              [s["consecutiveNoHit"] for s in res["steps"]] == [1, 2, 3], [s["consecutiveNoHit"] for s in res["steps"]])
        rec = hit[0]["recall"] if hit else {}
        check("A1-3", "字段齐：status/pool/threshold/why/consecutiveNoHit/hint",
              all(k in rec for k in ("status", "pool", "threshold", "why", "consecutiveNoHit", "hint")) and rec.get("status") == "no_hit",
              json.dumps(rec, ensure_ascii=False))
        # 契约 §3 字面判据（顶层镜像）
        df = d + "/logs/cognition/degrade.jsonl"
        jq = subprocess.run(["jq", "-e", ".consecutiveNoHit >= 3 and .hint != null", df], capture_output=True, text=True)
        check("A1-4", "契约 §3 字面 jq 判据退出码 0（顶层镜像字段）",
              jq.returncode == 0, "jq rc=%d %s" % (jq.returncode, jq.stderr.strip()[:120]))
        check("A1-5", "hint 文案与契约 §2 一致",
              rec.get("hint") == "认知层召回不足，建议决策层不依赖记忆注入", rec.get("hint"))

    # ---- A2 命中归零 ----
    seed = "降级契约判据事实：嵌入 mock 端口 11781 模型 mockdegr。"
    hitq = "嵌入 mock 端口 11781 模型 mockdegr 事实 判据 契约"
    check("A2-0", "mock 嵌入：seed 与 hit 查询 cos >= 0.65（可复算）",
          cosine(vec(seed), vec(hitq)) >= 0.65, round(cosine(vec(seed), vec(hitq)), 4))
    res2, d2 = run_scenario("a2", {}, [
        {"session": "s-a2", "step": 1, "query": seed},          # 空库 → no_hit (1)
        {"session": "s-a2", "step": 2, "query": q1},            # no_hit (2)
        {"session": "s-a2", "step": 3, "query": q2},            # no_hit (3) → 写 hint
        {"session": "s-a2", "step": 4, "query": hitq},          # 命中 → 归零
        {"session": "s-a2", "step": 5, "query": q3},            # no_hit (1)
        {"session": "s-a2", "step": 6, "query": "丁组探针：风扇转速 1800 转。"},  # no_hit (2)
    ])
    if "error" in res2:
        check("A2", "命中后计数归零", False, res2["error"])
    else:
        seq = [s["consecutiveNoHit"] for s in res2["steps"]]
        check("A2-1", "命中步后 consecutiveNoHit == 0", seq[3] == 0, seq)
        check("A2-2", "命中步确实注入（msgCount>1 且有 [COG 块）",
              res2["steps"][3]["msgCount"] > 1 and res2["steps"][3]["cogBlock"], res2["steps"][3])
        lines2 = degrade_lines(d2)
        check("A2-3", "命中后再 2 次 no_hit 不新增 degrade 行（仍 1 行，计数 1→2 < 3）",
              len(lines2) == 1 and seq[5] == 2, "行数=%d 序列=%s" % (len(lines2), seq))
        tdir = os.path.join(d2, "logs", "cognition")
        tlines = []
        for fn in os.listdir(tdir):
            if fn.startswith("trace-"):
                tlines += [json.loads(l) for l in open(os.path.join(tdir, fn), encoding="utf-8").read().splitlines() if l.strip()]
        skips = [l for l in tlines if l.get("event") == "skip" and l.get("reason") == "no_hit"]
        recalls = [l for l in tlines if l.get("event") == "recall"]
        check("A2-4", "trace 留痕：no_hit skip 带 consecutiveNoHit；recall 带 consecutiveNoHit=0",
              skips and all("consecutiveNoHit" in s for s in skips) and recalls and recalls[-1].get("consecutiveNoHit") == 0,
              "skip 计数=%s recall 计数=%s" % ([s.get("consecutiveNoHit") for s in skips], [r.get("consecutiveNoHit") for r in recalls]))

    # ---- A3 不阻塞宿主步 ----
    all_enter = all(s["kind"] == "enter" and s["msgCount"] >= 1 for s in res["steps"])
    no_inject_on_nohit = all(not s["cogBlock"] for s in res["steps"])
    check("A3-1", "3 个 no_hit 宿主步均返回 kind=enter 且 messages 非空（INV-5 fail-closed）",
          all_enter, [s["kind"] for s in res["steps"]])
    check("A3-2", "降级步不注入（无 [COG 块、msgCount 不变）", no_inject_on_nohit,
          [s["msgCount"] for s in res["steps"]])
    # 写失败也不阻塞：把 degrade.jsonl 路径被同名目录占用 → appendFileSync 必失败
    d4 = tempfile.mkdtemp(prefix="cog-degrade-a3-")
    os.makedirs(d4 + "/logs/cognition/degrade.jsonl", exist_ok=True)  # 同名目录 → appendFileSync 必失败
    cfgp = write_cfg(d4, {"tracePath": d4 + "/logs/cognition"})
    hstep = d4 + "/harness.mjs"
    with open(hstep, "w", encoding="utf-8") as f:
        f.write(HARNESS_JS)
    with open(d4 + "/steps.json", "w", encoding="utf-8") as f:
        json.dump([{"session": "s-a3", "step": i, "query": q} for i, q in enumerate([q1, q2, q3], 1)], f)
    r3 = subprocess.run(["node", hstep, cfgp, d4 + "/steps.json"], capture_output=True, text=True, timeout=60)
    if r3.returncode == 0:
        o3 = json.loads(r3.stdout)
        warned = any("degrade 写失败" in l for l in o3.get("logs", []))
        check("A3-3", "degrade 文件写失败（同名目录）仍返回宿主 decision，不抛不阻塞",
              all(s["kind"] == "enter" and s["msgCount"] >= 1 for s in o3["steps"]) and warned,
              "warn=%s steps=%s" % (warned, [s["kind"] for s in o3["steps"]]))
    else:
        check("A3-3", "degrade 写失败不阻塞宿主步", False, "node exit %d: %s" % (r3.returncode, r3.stderr[-300:]))

    # ---- A4 开关关闭不写文件 ----
    res4, d4b = run_scenario("a4", {"noHitHintEnabled": False}, [
        {"session": "s-a4", "step": i, "query": q}
        for i, q in enumerate([q1, q2, q3, q3, "戊组探针：轴承温度 41 摄氏度。"], 1)
    ])
    if "error" in res4:
        check("A4", "noHitHintEnabled=false 时不写 degrade.jsonl", False, res4["error"])
    else:
        lines4 = degrade_lines(d4b)
        check("A4-1", "开关关闭 → degrade.jsonl 行数 0（wc -l = 0）", len(lines4) == 0, len(lines4))
        check("A4-2", "开关关闭仍计数（streak=5），只是不落文件",
              res4["steps"][-1]["consecutiveNoHit"] == 5, res4["steps"][-1]["consecutiveNoHit"])
        check("A4-3", "开关关闭仍不阻塞宿主步", all(s["kind"] == "enter" and s["msgCount"] >= 1 for s in res4["steps"]))

    # ---- A5 阈值可配置 ----
    res5, d5 = run_scenario("a5", {"noHitHintThreshold": 2}, [
        {"session": "s-a5", "step": 1, "query": q1},
        {"session": "s-a5", "step": 2, "query": q2},
    ])
    if "error" in res5:
        check("A5", "noHitHintThreshold=2 → 第 2 次 no_hit 即写 hint", False, res5["error"])
    else:
        lines5 = degrade_lines(d5)
        check("A5-1", "阈值 2：第 1 次不写、第 2 次写（行数 1）", len(lines5) == 1 and lines5[0]["consecutiveNoHit"] == 2,
              [l.get("consecutiveNoHit") for l in lines5])

    print()
    print("=== 汇总 ===")
    print("PASS=%d FAIL=%d" % (PASS, FAIL))
    srv.shutdown()
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
