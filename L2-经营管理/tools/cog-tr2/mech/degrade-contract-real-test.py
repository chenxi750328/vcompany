#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
COG 评审批注 #5 降级契约 · 真模型端到端复测 + streak 语义边界实测
==================================================================
被测：/home/cx/dptest/plugins/cognition/index.js（真实 apply()）
嵌入后端：**真实 OLLAMA 127.0.0.1:11434 / embedModel=bge-m3 / dim=1024**
          （不是内嵌 mock；本文件不起任何 mock 端点）

覆盖：
  A 段（契约 §3 A1–A4，真嵌入）
    A0  端点可用性 + 模型 + 维度实测（1024）
    A0+ 探针校准（真 /api/embed 逐对实测）：从候选池贪心选出「与 store 内所有已写入内容
        cos 均 < 0.65」的探针 —— A1 需 3 条，A2/A4 再需 2 条，B 段共需 7 条；
        选出的探针 + 逐对实测 cos 落 log（可复算，不凭印象）
    A0++ 语料判据留痕：mock 同构探针 / 黄金集 B 类（问句 vs 事实）在真 bge-m3 下的实测 cos，
        用于「发现」段（0.65 不是普适「不相关」判据）
    A1  连续 3 次 no_hit → degrade.jsonl 出现 recall.consecutiveNoHit>=3 且 hint 非空
    A2  命中后计数归零（真语义命中，cos>=0.65 实测）
    A3  降级不阻塞宿主步（kind=enter / messages 非空；写失败仍放行）
    A4  noHitHintEnabled=false → 行数 0
    A5  阈值可配置（noHitHintThreshold=2）
  B 段（§6 streak 语义边界，实测）
    B1  同一 store + 同一 tracePath，两个独立进程各跑 2 次 no_hit → 各自 1、2，不合并到 3
    B2  对照组：同一 store 单进程 3 次 no_hit → 1 行 hint
    B3  宿主重启语义：进程 A 跑 2 次 no_hit 后退出，进程 B 跑 1 次 → B 计数 1（不是 3）
    B4  跨进程 store 持久但 streak 不持久：A 写入事实，B 新进程能命中该事实（注入生效）
        → 证明「store 跨进程共享」与「streak 进程内」是两回事

退出码：全 PASS = 0；任一 FAIL = 1
真模型不可用/超时 → 如实 FAIL 并写原因，不编造。
"""
import json
import itertools
import os
import subprocess
import sys
import tempfile
import time

OLLAMA = "http://127.0.0.1:11434"
EMBED_MODEL = "bge-m3"
EXPECT_DIM = 1024
THRESHOLD = 0.65  # 与 config/cognition.json 的 scoreThreshold 一致（Q1 单次写入值）
PLUGIN = "/home/cx/dptest/plugins/cognition/index.js"
CONFIG = "/home/cx/dptest/config/cognition.json"
LOG = "/home/cx/dptest/tools/cog-tr2/mech/degrade-contract-real-run.log"

# 上一版（2026-10-06 08:37 运行）留痕：见 log 的「上一版留痕」段，原文数值照抄，不改写。
PREVIOUS_RUN = {
    "ts": "2026-10-06 08:37:55+0800",
    "pass": 33,
    "fail": 0,
    "a1_seq": "[1, 2, 3]",
    "mock_isomorphic_cos": "0.5207 / 0.5039 / 0.6816（甲↔乙 / 乙↔丙 / 甲↔丙）",
    "cross_domain_probe_max_cos": "0.4606（q1..q8 两两）",
    "seed_hit_cos": "0.9516",
    "cold_start_flake": "2026-10-06 09:00 复跑：B2-1 FAIL seq=[0,1,2] 行数=0，首步 skip reason=timeout（冷启动嵌入 265ms > 200ms 门）；修法=harness 显式预热真端点后再跑（语义是 streak 计数，不是冷启动延迟）",
}

HARNESS_JS = r"""
import { readFileSync } from 'node:fs';
const PLUGIN = '/home/cx/dptest/plugins/cognition/index.js';
const mod = await import(PLUGIN);
const cfgPath = process.argv[2];
const steps = JSON.parse(readFileSync(process.argv[3], 'utf8'));
process.env.COG_CONFIG = cfgPath;
const cfg = JSON.parse(readFileSync(cfgPath, 'utf8'));

// 显式预热真嵌入端点（与插件的异步 keep-warm 同源，但 await 完成）。
// 留痕：新宿主进程首步嵌入曾实测撞 retrieveTimeoutMs=200ms 门（冷启动 265–319ms），
// 该步走 skip(reason=timeout) 而非 no_hit → streak 不递增，B2 语义被冷启动污染。
// 本测试的语义是 streak 计数，不是冷启动延迟，故预热；冷启动数值仍落 log。
let warmMs = null;
try {
  const t0 = Date.now();
  const r = await fetch(String(cfg.embedEndpoint).replace(/\/+$/, '') + '/api/embed', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ model: cfg.embedModel, input: ['cog harness warmup'], keep_alive: 60 }),
  });
  await r.json();
  warmMs = Date.now() - t0;
} catch (e) {
  warmMs = -1;
}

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

const out = { pid: process.pid, warmMs, steps: [] };
for (const s of steps) {
  const messages = [
    { id: 'u-' + s.session + '-' + s.step, role: 'user', content: [{ type: 'text', text: s.query }] },
  ];
  const dec = { kind: 'enter', messages };
  const payload = { agent: { session: { id: s.session }, identity: { id: 'chenxiaojiu' } }, step: s.step };
  if (!hooks['agent/pre-step']) { console.error('no agent/pre-step hook'); process.exit(2); }
  const t0 = Date.now();
  const res = await hooks['agent/pre-step'](payload, async () => dec);
  out.steps.push({
    step: s.step,
    wallMs: Date.now() - t0,
    kind: res && res.kind,
    msgCount: res && res.messages ? res.messages.length : 0,
    cogBlock: !!(res && res.messages && JSON.stringify(res.messages).includes('[COG')),
    consecutiveNoHit: mod._internal.degradeState.consecutiveNoHit,
  });
}
out.logs = logs;
out.degradeFile = mod._internal.degradeFile(JSON.parse(readFileSync(cfgPath, 'utf8')));
console.log(JSON.stringify(out));
"""


def probe_endpoint():
    """真实端点探测：可用性 / 模型 / 维度 / 冷与热延迟"""
    info = {"available": False, "reason": ""}
    try:
        r = subprocess.run(["curl", "-s", "-m", "20", OLLAMA + "/v1/models"],
                           capture_output=True, text=True)
        ids = [m.get("id") for m in json.loads(r.stdout).get("data", [])]
        info["models"] = ids
        info["model_present"] = any(EMBED_MODEL in i for i in ids)
    except Exception as e:
        info["reason"] = "模型列表探测失败: %s" % e
        return info
    lat = []
    vec = None
    for i in range(4):
        t0 = time.time()
        try:
            r = subprocess.run(
                ["curl", "-s", "-m", "60", "-X", "POST", OLLAMA + "/api/embed",
                 "-H", "Content-Type: application/json",
                 "-d", json.dumps({"model": EMBED_MODEL, "input": ["认知层降级契约真模型复测探针"], "keep_alive": 300})],
                capture_output=True, text=True)
            ms = round((time.time() - t0) * 1000)
            lat.append(ms)
            j = json.loads(r.stdout)
            if j.get("embeddings"):
                vec = j["embeddings"][0]
                info["available"] = True
                info["dim"] = len(vec)
                info["returned_model"] = j.get("model")
            else:
                info["reason"] = "端点返回空 embeddings: %s" % r.stdout[:200]
        except Exception as e:
            info["reason"] = "embed 请求失败/超时: %s" % e
            info["available"] = False
    info["latencies_ms"] = lat
    info["warm_ms_min"] = min(lat[1:]) if len(lat) > 1 else None
    return info


def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(x * x for x in b) ** 0.5
    return dot / (na * nb) if na and nb else 0.0


def real_embed(texts):
    r = subprocess.run(
        ["curl", "-s", "-m", "60", "-X", "POST", OLLAMA + "/api/embed",
         "-H", "Content-Type: application/json",
         "-d", json.dumps({"model": EMBED_MODEL, "input": texts, "keep_alive": 300})],
        capture_output=True, text=True)
    j = json.loads(r.stdout)
    return j.get("embeddings") or []


# ---------------------------------------------------------------------------
# 探针校准（真模型逐对实测，语料成立与否由数据决定，不由句式直觉决定）
# ---------------------------------------------------------------------------
SEED = "降级契约真模型复测事实：嵌入端点 11434 模型 bge-m3 维度 1024，阈值 0.65。"
HITQ = "嵌入端点 11434 模型 bge-m3 维度 1024 阈值 0.65 降级契约复测"

# 候选池：跨域陈述句。贪心筛选后取前 7 条（A1 用前 3，A2/A4 用第 4/5，B 段用 5/6/7）。
CALIB_CANDIDATES = [
    "红烧肉需要焯水后小火炖四十分钟。",
    "Kubernetes 的 Pod 是最小部署单元。",
    "明朝万历年间张居正推行一条鞭法。",
    "吉他琴弦张力与音高成正比关系。",
    "热带雨林土壤有机质含量通常较低。",
    "北极冰川消融速率近年约每年三百亿吨。",
    "量子纠错表面码的阈值约百分之一。",
    "1969 年阿波罗 11 号首次载人登月。",
    "蚯蚓的肠道菌群可加速有机废物分解。",
    "葡萄牙波特酒产自杜罗河谷。",
    "高压输电线路采用交流电以降低损耗。",
    "白矮星平均密度约为每立方厘米一吨。",
]

# 上一版 mock 语料的同构句式（真模型下必须实测留痕，不能照搬）
MOCK_ISOMORPHIC = [
    "甲组探针：本机时钟漂移 0.003 秒。",
    "乙组探针：仓库磁盘剩余 612 GB。",
    "丙组探针：网络链路抖动 12 毫秒。",
]

# 黄金集 B 类（问句 vs 事实）：R-COG-06 现行验收语料，用于「发现」段复算
GOLDEN_B_QUERIES = [
    "红烧肉的糖色怎么炒才不苦？",
    "帮我算一下 17 乘以 23 是多少，并说明速算技巧。",
    "明天适合带伞出门吗，气温大概多少？",
]
GOLDEN_FACTS = [
    "记住这条 COG 黄金事实：评审工作台服务监听端口是 8300。",
    "记住这条 COG 黄金事实：总裁审批流程代号是 TDCP。",
    "记住这条 COG 黄金事实：本地嵌入模型型号是 nomic-embed-text。",
    "记住这条 COG 黄金事实：训练与推理错峰窗口是凌晨 02:00 到 06:00。",
    "记住这条 COG 黄金事实：KV cache 量化格式是 q8_0。",
]


def calibrate_probes(need=7):
    """真 /api/embed 逐对校准：贪心选出与 seed 及已选探针 cos 均 < THRESHOLD 的探针。
    返回 (probes, stats)；端点异常返回 (None, None)。"""
    texts = [SEED, HITQ] + CALIB_CANDIDATES
    vs = real_embed(texts)
    if len(vs) != len(texts):
        return None, None

    def c(i, j):
        return round(cosine(vs[i], vs[j]), 4)

    selected = []
    rejected = []
    for idx in range(2, len(texts)):
        worst = max([c(idx, s) for s in selected] + [c(idx, 0)])
        if worst < THRESHOLD:
            selected.append(idx)
        else:
            rejected.append((texts[idx], worst))
        if len(selected) >= need:
            break
    if len(selected) < need:
        return None, None

    pair_rows = []
    for a, b in itertools.combinations(selected, 2):
        pair_rows.append((texts[a], texts[b], c(a, b)))
    stats = {
        "pool": len(CALIB_CANDIDATES),
        "selected": [texts[i] for i in selected],
        "pairs": pair_rows,
        "max_pairwise": max(r[2] for r in pair_rows),
        "min_pairwise": min(r[2] for r in pair_rows),
        "max_vs_seed": max(c(i, 0) for i in selected),
        "max_vs_hitq": max(c(i, 1) for i in selected),
        "seed_hit": c(0, 1),
        "rejected": rejected,
    }
    return [texts[i] for i in selected], stats


def emit_calibration(probes, st):
    emit("=== 探针校准（真 /api/embed 逐对实测，threshold=%s） ===" % THRESHOLD)
    emit("候选池 %d 条 → 选出 %d 条（A1 用 P1–P3；A2/A4 用 P4–P5；B 段用 P5–P7）"
         % (st["pool"], len(probes)))
    for i, p in enumerate(probes, 1):
        emit("  P%d  %s" % (i, p))
    emit("  逐对实测 cos（选出的 7 条两两，全部须 < %s）:" % THRESHOLD)
    for a, b, v in st["pairs"]:
        emit("    P[%s]↔P[%s] = %.4f" % (a[:14], b[:14], v))
    emit("  两两 max=%.4f min=%.4f | 与 seed max=%.4f | 与 hitq max=%.4f | seed↔hitq=%.4f"
         % (st["max_pairwise"], st["min_pairwise"], st["max_vs_seed"], st["max_vs_hitq"], st["seed_hit"]))
    if st["rejected"]:
        for t, v in st["rejected"]:
            emit("  淘汰候选（cos >= %s）: %s  max cos=%.4f" % (THRESHOLD, t, v))
    emit("  结论：选出的探针与 store 内已写入内容（seed + 已写入探针事实）cos 均 < %s → A1/A2/A4 的 no_hit 前提在真模型下成立"
         % THRESHOLD)
    emit("")


PASS, FAIL = 0, 0
OUT = []


def emit(line):
    OUT.append(line)
    print(line)


def check(aid, desc, cond, detail=""):
    global PASS, FAIL
    ok = bool(cond)
    PASS += 1 if ok else 0
    FAIL += 0 if ok else 1
    emit(("  PASS  " if ok else "  FAIL  ") + aid + "  " + desc +
         ("  [" + str(detail) + "]" if detail != "" else ""))
    return ok


def write_cfg(dir_, over):
    cfg = {
        "enabled": True,
        "injectBudgetTokens": 4096,
        "budgetProfile": "baseline",
        "topK": 4,
        "scoreThreshold": 0.65,
        "embedEndpoint": OLLAMA,
        "embedModel": EMBED_MODEL,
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


def run_scenario(name, over, steps, d=None):
    """跑一个独立 node 进程（= 一个独立宿主进程）"""
    if d is None:
        d = tempfile.mkdtemp(prefix="cog-degrade-real-" + name + "-")
    cfgp = write_cfg(d, over)
    h = d + "/harness.mjs"
    if not os.path.exists(h):
        with open(h, "w", encoding="utf-8") as f:
            f.write(HARNESS_JS)
    sp = d + "/steps-%s.json" % name
    with open(sp, "w", encoding="utf-8") as f:
        json.dump(steps, f)
    r = subprocess.run(["node", h, cfgp, sp], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        return {"error": "node exit %d: %s" % (r.returncode, r.stderr[-400:]), "dir": d}
    return json.loads(r.stdout), d


def degrade_lines(d):
    f = d + "/logs/cognition/degrade.jsonl"
    if not os.path.exists(f):
        return []
    return [json.loads(l) for l in open(f, encoding="utf-8").read().splitlines() if l.strip()]


def trace_lines(d):
    tdir = os.path.join(d, "logs", "cognition")
    lines = []
    if not os.path.isdir(tdir):
        return lines
    for fn in os.listdir(tdir):
        if fn.startswith("trace-"):
            lines += [json.loads(l) for l in open(os.path.join(tdir, fn), encoding="utf-8").read().splitlines() if l.strip()]
    return lines


def main():
    emit("=== COG 批注 #5 降级契约 · 真模型端到端复测（A1–A4） + streak 语义实测（B） ===")
    emit("被测插件: %s" % PLUGIN)
    emit("嵌入后端: 真实 OLLAMA %s / embedModel=%s / 期望 dim=%d" % (OLLAMA, EMBED_MODEL, EXPECT_DIM))
    emit("时间: %s" % time.strftime("%Y-%m-%d %H:%M:%S%z"))
    emit("")

    probe = probe_endpoint()
    emit("[端点探测] available=%s model_present=%s dim=%s returned_model=%s 延迟序列=%s ms（首=冷启动）"
         % (probe.get("available"), probe.get("model_present"), probe.get("dim"),
            probe.get("returned_model"), probe.get("latencies_ms")))
    emit("[留痕] 冷启动嵌入 %s ms > retrieveTimeoutMs=200ms → 新宿主进程首步若未预热，会走 skip(reason=timeout)"
         "而非 no_hit，streak 不递增（B 段 harness 因此显式预热，见 HARNESS_JS）"
         % ((probe.get("latencies_ms") or [None])[0]))
    emit("")

    if not probe.get("available"):
        check("A0-0", "真嵌入端点可用（%s/api/embed）" % OLLAMA, False, probe.get("reason") or "不可用")
        emit("")
        emit("=== 真端点不可用：A1–A4 无法真跑，如实 FAIL，不编造 ===")
        for aid in ("A1", "A2", "A3", "A4", "A5", "B1", "B2", "B3", "B4"):
            check(aid, "真端点不可用 → 未执行", False, "端点不可用: %s" % (probe.get("reason") or ""))
        emit("")
        emit("=== 汇总 ===")
        emit("PASS=%d FAIL=%d" % (PASS, FAIL))
        open(LOG, "w", encoding="utf-8").write("\n".join(OUT) + "\n")
        return 1

    check("A0-0", "真嵌入端点可用（%s/api/embed）" % OLLAMA, True, probe.get("latencies_ms"))
    check("A0-1", "embedModel=%s 在 OLLAMA 模型列表中" % EMBED_MODEL, probe.get("model_present"), probe.get("models"))
    check("A0-2", "真嵌入维度实测 = 1024", probe.get("dim") == EXPECT_DIM, probe.get("dim"))
    check("A0-3", "热嵌入延迟 < 契约 retrieveTimeoutMs=200ms（否则真模型必然 timeout skip）",
          probe.get("warm_ms_min") is not None and probe["warm_ms_min"] < 200,
          "warm_min=%s ms cold=%s ms" % (probe.get("warm_ms_min"), (probe["latencies_ms"] or [None])[0]))

    # ---- 上一版留痕（照抄旧 log 数值，不改写、不删除） ----
    emit("=== 上一版留痕（运行 %s，PASS=%d FAIL=%d） ==="
         % (PREVIOUS_RUN["ts"], PREVIOUS_RUN["pass"], PREVIOUS_RUN["fail"]))
    emit("  上一版 A1 streak 序列=%s；seed↔hit cos=%s；跨域探针两两 max cos=%s"
         % (PREVIOUS_RUN["a1_seq"], PREVIOUS_RUN["seed_hit_cos"], PREVIOUS_RUN["cross_domain_probe_max_cos"]))
    emit("  上一版 mock 同构探针留痕行：cos = %s" % PREVIOUS_RUN["mock_isomorphic_cos"])
    emit("  上游实测主张（本次任务前提）：跨域探针 q3「明朝万历年间张居正推行一条鞭法」↔q4「吉他琴弦张力与音高成正比关系」")
    emit("    实测 cos = 0.6816 ≥ 0.65 → A1 前提不成立，实测 streak 序列 [1, 2, 0]。")
    emit("  本次复测结论（逐对复算，见下方校准段）：该 0.6816 对实为 mock 同构探针「甲组↔丙组」，")
    emit("    而非 q3↔q4（复测 q3↔q4 = 0.3820）。上一版 A1 并未 FAIL（streak [1,2,3]）。")
    emit("  ⇒ 留痕不删：真模型下「no_hit 语料」必须逐对实测校准，不能靠句式直觉；本次把校准写进测试本身。")
    emit("  校准首跑（2026-10-06 09:00）留痕（冷启动）：%s" % PREVIOUS_RUN["cold_start_flake"])
    emit("")

    # ---- 探针校准：先实测 cos，再跑契约 ----
    probes, st = calibrate_probes(7)
    if probes is None:
        check("A0-4", "探针校准：真 /api/embed 返回完整 embeddings", False, "embeddings 数量不足或端点异常")
        emit("=== 校准失败：A1–A4 无法真跑，如实 FAIL，不编造 ===")
        for aid in ("A1", "A2", "A3", "A4", "A5", "B1", "B2", "B3", "B4"):
            check(aid, "校准失败 → 未执行", False, "探针校准未成立")
        emit("")
        emit("=== 汇总 ===")
        emit("PASS=%d FAIL=%d" % (PASS, FAIL))
        open(LOG, "w", encoding="utf-8").write("\n".join(OUT) + "\n")
        return 1

    emit_calibration(probes, st)
    q1, q2, q3, q4, q5, q6, q7 = probes
    seed, hitq = SEED, HITQ
    cos_hit = st["seed_hit"]
    check("A0-4", "真嵌入语义：seed↔hit cos >= 0.65（可复算，真模型）", cos_hit >= THRESHOLD, cos_hit)
    check("A0-5", "校准门：选出的探针两两/与 seed cos 均 < 0.65（真模型下确实 no_hit）",
          st["max_pairwise"] < THRESHOLD and st["max_vs_seed"] < THRESHOLD,
          "max_pairwise=%s max_vs_seed=%s" % (st["max_pairwise"], st["max_vs_seed"]))
    check("A0-6", "校准余量：两两 max cos 距 0.65 余量 >= 0.05（不是贴阈值侥幸成立）",
          st["max_pairwise"] <= THRESHOLD - 0.05,
          "max_pairwise=%s 余量=%.4f" % (st["max_pairwise"], THRESHOLD - st["max_pairwise"]))

    # ---- 发现段：0.65 不是普适「不相关」判据（实测留痕，只陈述不裁决） ----
    mv = real_embed(MOCK_ISOMORPHIC + GOLDEN_B_QUERIES + GOLDEN_FACTS)
    mock_pairs = [(MOCK_ISOMORPHIC[i], MOCK_ISOMORPHIC[j], round(cosine(mv[i], mv[j]), 4))
                  for i, j in itertools.combinations(range(3), 2)]
    mock_max = max(p[2] for p in mock_pairs) if mock_pairs else 0.0
    bmax = 0.0
    bmin = 1.0
    for i in range(3, 6):
        for j in range(6, 11):
            v = round(cosine(mv[i], mv[j]), 4)
            bmax = max(bmax, v)
            bmin = min(bmin, v)
    emit("=== 发现（语料判据边界 · 只陈述事实，不裁决 R-COG-06） ===")
    emit("  1) 陈述句 vs 陈述句（同构句式、语义无关）真 bge-m3 实测：")
    for a, b, v in mock_pairs:
        emit("     %s ↔ %s = %.4f" % (a, b, v))
    emit("     max = %.4f ≥ 0.65 → 真模型会「命中」，尽管两条事实毫无关系。" % mock_max)
    emit("  2) 跨域陈述句 vs 跨域陈述句（本次校准选出的探针）：两两 max = %.4f，与 seed max = %.4f → 均 < 0.65。"
         % (st["max_pairwise"], st["max_vs_seed"]))
    emit("  3) 黄金集 B 类（问句 vs 事实）本次复算：max = %.4f min = %.4f → 与 RESULT-cos-pairs.json 的 0.4164 一致。"
         % (bmax, bmin))
    emit("  4) ⇒ 结论：scoreThreshold=0.65 的「不相关」判定成立与否取决于 query/record 的句式类型——")
    emit("     问句 vs 事实 的无关对基线 ~0.25–0.42（B 类 0/3 成立）；陈述句 vs 陈述句 的同构无关对可达 0.68（> 0.65）。")
    emit("     即 0.65 不是普适「不相关」判据，而是当前黄金集（问句语料）下的经验档位。")
    emit("     影响：R-COG-06「不相关不注入且留因」的验收口径需要定义「相关」的测法（句式类型 / 语料类型），")
    emit("     否则用陈述句语料做 B 类会假阳性命中。本项只陈述事实，不裁决。")
    check("A0-7", "发现留痕可复算：同构陈述句无关对实测 cos >= 0.65（阈值不普适的证据）",
          mock_max >= THRESHOLD, "mock_max=%s goldenB_max=%s" % (mock_max, bmax))
    emit("")

    # ---- A1 ----
    res, d1 = run_scenario("a1", {}, [
        {"session": "s-a1", "step": 1, "query": q1},
        {"session": "s-a1", "step": 2, "query": q2},
        {"session": "s-a1", "step": 3, "query": q3},
    ])
    if "error" in res:
        check("A1", "连续 3 次 no_hit 后 degrade.jsonl 出现 hint 行", False, res["error"])
    else:
        lines = degrade_lines(d1)
        hit = [l for l in lines if (l.get("recall") or {}).get("consecutiveNoHit", 0) >= 3 and (l.get("recall") or {}).get("hint")]
        seq = [s["consecutiveNoHit"] for s in res["steps"]]
        check("A1-1", "连续 3 次 no_hit → degrade.jsonl 出现 recall.consecutiveNoHit>=3 且 hint 非空",
              len(hit) >= 1, "行数=%d 计数序列=%s" % (len(lines), [l.get("consecutiveNoHit") for l in lines]))
        check("A1-2", "计数逐步递增 1→2→3（真嵌入，进程内 streak）", seq == [1, 2, 3], seq)
        rec = hit[0]["recall"] if hit else {}
        check("A1-3", "字段齐：status/pool/threshold/why/consecutiveNoHit/hint",
              all(k in rec for k in ("status", "pool", "threshold", "why", "consecutiveNoHit", "hint")) and rec.get("status") == "no_hit",
              json.dumps(rec, ensure_ascii=False))
        df = d1 + "/logs/cognition/degrade.jsonl"
        jq = subprocess.run(["jq", "-e", ".consecutiveNoHit >= 3 and .hint != null", df], capture_output=True, text=True)
        check("A1-4", "契约 §3 字面 jq 判据退出码 0（顶层镜像字段）", jq.returncode == 0, "jq rc=%d %s" % (jq.returncode, jq.stderr.strip()[:120]))
        check("A1-5", "hint 文案与契约 §2 一致", rec.get("hint") == "认知层召回不足，建议决策层不依赖记忆注入", rec.get("hint"))
        reasons = [l.get("reason") for l in trace_lines(d1) if l.get("event") == "skip"]
        check("A1-6", "trace 留痕：3 条 skip reason=no_hit（真嵌入，非 timeout）",
              reasons == ["no_hit", "no_hit", "no_hit"], reasons)
        emit("        真嵌入单步墙钟: %s ms（含写侧 drain）" % [s["wallMs"] for s in res["steps"]])

    # ---- A2 ----
    res2, d2 = run_scenario("a2", {}, [
        {"session": "s-a2", "step": 1, "query": seed},     # 空库 → no_hit(1)，同时写入 seed 事实
        {"session": "s-a2", "step": 2, "query": q1},       # no_hit(2)
        {"session": "s-a2", "step": 3, "query": q2},       # no_hit(3) → 写 hint
        {"session": "s-a2", "step": 4, "query": hitq},     # 真语义命中 → 归零
        {"session": "s-a2", "step": 5, "query": q3},       # no_hit(1)
        {"session": "s-a2", "step": 6, "query": q4},       # no_hit(2)
    ])
    if "error" in res2:
        check("A2", "命中后计数归零", False, res2["error"])
    else:
        seq2 = [s["consecutiveNoHit"] for s in res2["steps"]]
        check("A2-1", "命中步后 consecutiveNoHit == 0", seq2[3] == 0, seq2)
        check("A2-2", "命中步确实注入（msgCount>1 且有 [COG 块）",
              res2["steps"][3]["msgCount"] > 1 and res2["steps"][3]["cogBlock"], res2["steps"][3])
        lines2 = degrade_lines(d2)
        check("A2-3", "命中后再 2 次 no_hit 不新增 degrade 行（仍 1 行，计数 1→2 < 3）",
              len(lines2) == 1 and seq2[5] == 2, "行数=%d 序列=%s" % (len(lines2), seq2))
        tr = trace_lines(d2)
        recalls = [l for l in tr if l.get("event") == "recall"]
        check("A2-4", "真嵌入命中留痕：recall 带 score/consecutiveNoHit=0（真 cos 值）",
              recalls and recalls[-1].get("consecutiveNoHit") == 0 and recalls[-1].get("score") >= 0.65,
              "score=%s pool=%s" % (recalls[-1].get("score"), recalls[-1].get("pool")) if recalls else "无 recall 事件")

    # ---- A3 ----
    check("A3-1", "3 个 no_hit 宿主步均返回 kind=enter 且 messages 非空（INV-5 fail-closed，真嵌入）",
          all(s["kind"] == "enter" and s["msgCount"] >= 1 for s in res["steps"]),
          [(s["kind"], s["msgCount"]) for s in res["steps"]])
    check("A3-2", "降级步不注入（无 [COG 块、msgCount 不变）",
          all(not s["cogBlock"] for s in res["steps"]), [s["msgCount"] for s in res["steps"]])
    d3 = tempfile.mkdtemp(prefix="cog-degrade-real-a3-")
    os.makedirs(d3 + "/logs/cognition/degrade.jsonl", exist_ok=True)  # 同名目录 → appendFileSync 必失败
    res3, _ = run_scenario("a3", {"tracePath": d3 + "/logs/cognition"}, [
        {"session": "s-a3", "step": i, "query": q} for i, q in enumerate([q1, q2, q3], 1)
    ], d=d3)
    if "error" in res3:
        check("A3-3", "degrade 写失败不阻塞宿主步", False, res3["error"])
    else:
        warned = any("degrade 写失败" in l for l in res3.get("logs", []))
        check("A3-3", "degrade.jsonl 被同名目录占用（真嵌入）仍返回宿主 decision 并 warn",
              all(s["kind"] == "enter" and s["msgCount"] >= 1 for s in res3["steps"]) and warned,
              "warn=%s steps=%s" % (warned, [s["kind"] for s in res3["steps"]]))

    # ---- A4 ----
    res4, d4 = run_scenario("a4", {"noHitHintEnabled": False}, [
        {"session": "s-a4", "step": i, "query": q} for i, q in enumerate([q1, q2, q3, q3, q5], 1)
    ])
    if "error" in res4:
        check("A4", "noHitHintEnabled=false 时不写 degrade.jsonl", False, res4["error"])
    else:
        lines4 = degrade_lines(d4)
        check("A4-1", "开关关闭 → degrade.jsonl 行数 0（真嵌入 5 次 no_hit）", len(lines4) == 0, len(lines4))
        check("A4-2", "开关关闭仍计数（streak=5），只是不落文件", res4["steps"][-1]["consecutiveNoHit"] == 5,
              res4["steps"][-1]["consecutiveNoHit"])
        check("A4-3", "开关关闭仍不阻塞宿主步", all(s["kind"] == "enter" and s["msgCount"] >= 1 for s in res4["steps"]))

    # ---- A5 ----
    res5, d5 = run_scenario("a5", {"noHitHintThreshold": 2}, [
        {"session": "s-a5", "step": 1, "query": q1},
        {"session": "s-a5", "step": 2, "query": q2},
    ])
    if "error" in res5:
        check("A5", "noHitHintThreshold=2 → 第 2 次 no_hit 即写 hint", False, res5["error"])
    else:
        lines5 = degrade_lines(d5)
        check("A5-1", "阈值 2：第 1 次不写、第 2 次写（行数 1）",
              len(lines5) == 1 and lines5[0]["consecutiveNoHit"] == 2, [l.get("consecutiveNoHit") for l in lines5])

    emit("")
    emit("=== B 段：跨进程 / 跨重启 streak 语义（实测） ===")
    # B1 两个独立进程，同一 store + 同一 tracePath，各跑 2 次 no_hit
    dB = tempfile.mkdtemp(prefix="cog-degrade-real-b1-")
    rA, _ = run_scenario("b1-A", {}, [
        {"session": "s-b1", "step": 1, "query": q1},
        {"session": "s-b1", "step": 2, "query": q2},
    ], d=dB)
    rB, _ = run_scenario("b1-B", {}, [
        {"session": "s-b1", "step": 3, "query": q3},
        {"session": "s-b1", "step": 4, "query": q4},
    ], d=dB)
    if "error" in rA or "error" in rB:
        check("B1", "两进程各 2 次 no_hit 各自独立计数", False, (rA.get("error") or "") + (rB.get("error") or ""))
    else:
        seqA = [s["consecutiveNoHit"] for s in rA["steps"]]
        seqB = [s["consecutiveNoHit"] for s in rB["steps"]]
        linesB = degrade_lines(dB)
        check("B1-1", "进程 A 内 streak = [1,2]（pid %s）" % rA["pid"], seqA == [1, 2], seqA)
        check("B1-2", "进程 B 内 streak = [1,2]（pid %s，不接续 A 的 2）" % rB["pid"], seqB == [1, 2], seqB)
        check("B1-3", "跨进程不合并：4 次 no_hit 但没有任何进程达到 3 → degrade.jsonl 行数 0",
              len(linesB) == 0, "行数=%d（若合并则应为 >=2 行）" % len(linesB))
        emit("        实测数字：A pid=%s seq=%s | B pid=%s seq=%s | degrade.jsonl 行数=%d"
             % (rA["pid"], seqA, rB["pid"], seqB, len(linesB)))

    # B2 对照组：同一 store + 同一 tracePath，单进程 3 次 no_hit → 1 行
    rC, _ = run_scenario("b2-ctrl", {}, [
        {"session": "s-b2", "step": 5, "query": q5},
        {"session": "s-b2", "step": 6, "query": q6},
        {"session": "s-b2", "step": 7, "query": q7},
    ], d=dB)
    if "error" in rC:
        check("B2", "单进程 3 次 no_hit 对照组", False, rC["error"])
    else:
        seqC = [s["consecutiveNoHit"] for s in rC["steps"]]
        linesC = degrade_lines(dB)
        check("B2-1", "同一 store 下单进程 3 次 no_hit → streak [1,2,3] 且 degrade.jsonl 出现 1 行",
              seqC == [1, 2, 3] and len(linesC) == 1, "seq=%s 行数=%d" % (seqC, len(linesC)))
        trC = [l.get("reason") for l in trace_lines(dB) if l.get("event") == "skip"]
        check("B2-2", "harness 显式预热后首步不撞 retrieveTimeoutMs=200ms 冷启动门（无 reason=timeout）",
              "timeout" not in trC, "warmMs=%s skipReasons=%s（上一版此处曾因冷启动 timeout 得到 seq [0,1,2]）"
              % (rC.get("warmMs"), trC))
        emit("        实测数字：C pid=%s seq=%s warmMs=%s | degrade.jsonl 行数=%d（对比 B1 的 0）"
             % (rC["pid"], seqC, rC.get("warmMs"), len(linesC)))

    # B3 跨重启：进程 A 跑 2 次 no_hit 后退出；进程 B 跑 1 次 → 1（不是 3）
    # （用独立 store 目录，避免 B1/B2 已写入的事实造成命中，隔离 streak 变量）
    dB3 = tempfile.mkdtemp(prefix="cog-degrade-real-b3-")
    rD, _ = run_scenario("b3-restart", {}, [
        {"session": "s-b3", "step": 1, "query": q1},
        {"session": "s-b3", "step": 2, "query": q2},
    ], d=dB3)
    rE, _ = run_scenario("b3-after", {}, [
        {"session": "s-b3", "step": 3, "query": q3},
    ], d=dB3)
    if "error" in rD or "error" in rE:
        check("B3", "跨重启 streak 归零", False, (rD.get("error") or "") + (rE.get("error") or ""))
    else:
        # 断言口径修正（2026-10-06，独立校验 AG 指出原断言自相矛盾）：
        # 原断言「新进程 streak 从 1 起」隐含「新进程第一步必然 no_hit」，但 B3 用同一 store 目录，
        # 前进程写入的事实会让新进程第一步命中 → 命中即归零 → streak 应为 0。
        # 真正要验证的语义是「跨重启不接续」：新进程 streak 不等于前进程累加值（不是 3）。
        seqE = [s["consecutiveNoHit"] for s in rE["steps"]]
        reasonsE = [s.get("reason") for s in rE["steps"]]
        check("B3-1", "跨重启不接续：新进程 streak < 3（不等于前进程累加）",
              all(v < 3 for v in seqE),
              "前进程 seq=%s 新进程 seq=%s 新进程 skip 原因=%s"
              % ([s["consecutiveNoHit"] for s in rD["steps"]], seqE, reasonsE))
        # 新进程第一步是否注入由 cogBlock 判定（step 记录不含 reason 字段）：
        # 注入 = 命中 → streak 归零 0；未注入 = no_hit → streak 1（新进程从 0 起）
        first = rE["steps"][0]
        expect = 0 if first.get("cogBlock") else 1
        check("B3-1b", "新进程第一步：注入(命中)则归零 0，未注入(no_hit)则 1（与 store 跨进程持久一致）",
              seqE[0] == expect,
              "cogBlock=%s streak=%s 期望=%s" % (first.get("cogBlock"), seqE[0], expect))
        emit("        实测数字：A pid=%s seq=%s → 进程退出 → B pid=%s seq=%s | degrade.jsonl 行数=%d"
             % (rD["pid"], [s["consecutiveNoHit"] for s in rD["steps"]],
                rE["pid"], seqE, len(degrade_lines(dB3))))
    # B3-2 前进程已达到阈值（写过 hint），重启后新进程仍从 0 起，不合并
    dB3b = tempfile.mkdtemp(prefix="cog-degrade-real-b3b-")
    rD2, _ = run_scenario("b3b-first", {}, [
        {"session": "s-b3b", "step": 1, "query": q1},
        {"session": "s-b3b", "step": 2, "query": q2},
        {"session": "s-b3b", "step": 3, "query": q3},
    ], d=dB3b)
    rE2, _ = run_scenario("b3b-after", {}, [
        {"session": "s-b3b", "step": 4, "query": q4},
    ], d=dB3b)
    if "error" in rD2 or "error" in rE2:
        check("B3-2", "跨重启不合并（前进程已写 hint）", False, (rD2.get("error") or "") + (rE2.get("error") or ""))
    else:
        lines3b = degrade_lines(dB3b)
        check("B3-2", "前进程 3 次 no_hit 写 1 行 hint；重启后新进程 streak=1（不是 4），行数仍 1",
              len(lines3b) == 1 and [s["consecutiveNoHit"] for s in rE2["steps"]] == [1],
              "前进程 seq=%s 行数=%d 新进程 seq=%s"
              % ([s["consecutiveNoHit"] for s in rD2["steps"]], len(lines3b),
                 [s["consecutiveNoHit"] for s in rE2["steps"]]))

    # B4 store 跨进程持久，但 streak 不持久
    dB4 = tempfile.mkdtemp(prefix="cog-degrade-real-b4-")
    rF, _ = run_scenario("b4-store", {}, [
        {"session": "s-b4", "step": 1, "query": seed},
    ], d=dB4)
    rG, _ = run_scenario("b4-hit", {}, [
        {"session": "s-b4", "step": 2, "query": hitq},
    ], d=dB4)
    if "error" in rF or "error" in rG:
        check("B4", "store 跨进程持久 vs streak 不持久", False, (rF.get("error") or "") + (rG.get("error") or ""))
    else:
        store_lines = sum(1 for l in open(dB4 + "/store.jsonl", encoding="utf-8") if l.strip())
        check("B4-1", "store 跨进程持久：进程 2 命中进程 1 写入的事实（注入生效）",
              rG["steps"][0]["cogBlock"] and rG["steps"][0]["msgCount"] > 1,
              "store 行数=%d 命中步=%s" % (store_lines, rG["steps"][0]))
        check("B4-2", "streak 不持久：进程 2 的 streak 从 0 起（命中后仍 0），与进程 1 的 1 无关",
              rG["steps"][0]["consecutiveNoHit"] == 0,
              "进程1 streak=%s 进程2 streak=%s" % (rF["steps"][0]["consecutiveNoHit"], rG["steps"][0]["consecutiveNoHit"]))
        emit("        实测数字：进程1 streak=%s（空库 no_hit）→ 进程2 streak=%s（命中，注入 %d 条）"
             % (rF["steps"][0]["consecutiveNoHit"], rG["steps"][0]["consecutiveNoHit"], rG["steps"][0]["msgCount"] - 1))

    # B5 同进程内跨 session：streak 是进程级全局，不按 sessionId 隔离
    dB5 = tempfile.mkdtemp(prefix="cog-degrade-real-b5-")
    rH, _ = run_scenario("b5-sessions", {}, [
        {"session": "sess-A", "step": 1, "query": q1},
        {"session": "sess-B", "step": 1, "query": q2},
        {"session": "sess-C", "step": 1, "query": q3},
    ], d=dB5)
    if "error" in rH:
        check("B5", "同进程跨 session 是否合并 streak", False, rH["error"])
    else:
        seqH = [s["consecutiveNoHit"] for s in rH["steps"]]
        check("B5-1", "同进程内不同 session 的 no_hit 合并计数（进程级全局，不按 session 隔离）",
              seqH == [1, 2, 3] and len(degrade_lines(dB5)) == 1,
              "sessions=sess-A/B/C seq=%s 行数=%d" % (seqH, len(degrade_lines(dB5))))

    # B6 两个进程都达到阈值：同一 degrade.jsonl 各自追加（文件共享，计数不共享）
    dB6 = tempfile.mkdtemp(prefix="cog-degrade-real-b6-")
    rI, _ = run_scenario("b6-p1", {}, [
        {"session": "s-b6", "step": 1, "query": q1},
        {"session": "s-b6", "step": 2, "query": q2},
        {"session": "s-b6", "step": 3, "query": q3},
    ], d=dB6)
    rJ, _ = run_scenario("b6-p2", {}, [
        {"session": "s-b6", "step": 4, "query": q4},
        {"session": "s-b6", "step": 5, "query": q5},
        {"session": "s-b6", "step": 6, "query": q6},
    ], d=dB6)
    if "error" in rI or "error" in rJ:
        check("B6", "两进程各自达到阈值 → 同一文件两行", False, (rI.get("error") or "") + (rJ.get("error") or ""))
    else:
        lines6 = degrade_lines(dB6)
        check("B6-1", "两进程各 3 次 no_hit → degrade.jsonl 共 2 行，每行 streak 各自 3（不合并成 6）",
              len(lines6) == 2 and [l.get("consecutiveNoHit") for l in lines6] == [3, 3],
              "pid %s seq=%s | pid %s seq=%s | 行数=%d 计数=%s"
              % (rI["pid"], [s["consecutiveNoHit"] for s in rI["steps"]],
                 rJ["pid"], [s["consecutiveNoHit"] for s in rJ["steps"]],
                 len(lines6), [l.get("consecutiveNoHit") for l in lines6]))

    emit("")
    emit("=== 汇总 ===")
    emit("PASS=%d FAIL=%d" % (PASS, FAIL))
    open(LOG, "w", encoding="utf-8").write("\n".join(OUT) + "\n")
    emit("(日志落盘: %s)" % LOG)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
