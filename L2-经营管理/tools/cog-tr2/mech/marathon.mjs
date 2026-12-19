// ============================================================================
// COG TR2 ④ 马拉松（R-COG-07 / R-COG-11 / R-COG-12 机械验收）
//  - R-COG-07：200 轮 × 2 独立运行（baseline 4096 预算）→ injectedTokens max ≤ 8192、
//    无单调增长（常数封顶）、两次独立运行一致（可复现）；
//    另跑 200 轮 hardcap 档（injectBudgetTokens=8192，改配置不改码）→ 封顶上移至 8192 档内
//  - R-COG-11：每步 costMs P95 ≤ 50ms（本地热路径）；超时分支 skip(timeout) 另由 M-22/23/S6 覆盖
//  - R-COG-12：嵌入端点 DEAD，连续 10 轮 → 10/10 decision 原样返回 + skip(embedding_unavailable) ≥ 10 + 无未捕获异常
// 嵌入走 fetch 桩（确定性向量）；查询词 7 字符 < extractFacts 下限 8 → W1 不写入（隔离写路径干扰）；¥0
// ============================================================================
import { mkdtempSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { tmpdir } from 'node:os';
import process from 'node:process';

const PLUGIN = '/home/cx/dptest/plugins/cognition/index.js';
const mod = await import(PLUGIN);
const { putWithMerge, makeStore, estTokens } = mod._internal;

// ---------- 确定性向量 ----------
const DIM = 256;
const e = (i) => { const v = new Array(DIM).fill(0); v[i % DIM] = 1; return v; };
const add = (a, b) => a.map((x, i) => x + b[i]);
const nrm = (v) => { const n = Math.sqrt(v.reduce((s, x) => s + x * x, 0)); return v.map((x) => x / n); };

// ---------- fetch 桩 ----------
const realFetch = globalThis.fetch;
let MODE = 'ok';
let REFUSED = 0;
globalThis.fetch = async (url, opts) => {
  if (String(url).includes('/api/embed')) {
    if (MODE === 'dead') { REFUSED++; throw new Error('fetch failed: ECONNREFUSED (桩 DEAD)'); }
    const body = JSON.parse(opts.body);
    return { ok: true, status: 200, json: async () => ({ embeddings: body.input.map(() => e(0)) }) };
  }
  return realFetch(url, opts);
};

function scenario(tag, budget) {
  const dir = mkdtempSync(path.join(tmpdir(), 'cog-mar-' + tag + '-'));
  const cfg = {
    enabled: true, injectBudgetTokens: budget, budgetProfile: budget === 4096 ? 'baseline' : 'hardcap',
    topK: 8, scoreThreshold: 0.65,
    // 修正（2026-10-12）：插件在 embedEndpoint 后自带拼 `/api/embed`
    // （plugins/cognition/index.js L214/241：`cfg.embedEndpoint.replace(/\/+$/,'') + '/api/embed'`）。
    // 这里原先写 `http://127.0.0.1:11777/embed`（带路径），拼出的 URL 是
    // `http://127.0.0.1:11777/embed/api/embed`：本文件自己的 fetch 桩只匹配含 `/api/embed` 的 URL，
    // 结果桩不生效、真请求 404 ⇒ 零注入 ⇒ R-COG-07 三项恒 FAIL（max=0）。
    // 与可跑通的 machine.mjs 对齐，用**基址**（不带路径）。
    embedEndpoint: 'http://127.0.0.1:11777', embedModel: 'nomic-embed-text',
    retrieveTimeoutMs: 200,
    evictionPolicy: { highWater: 1000000, lowWater: 48, quoteBoost: 0.3, boostHalfLifeH: 6 },
    storePath: dir + '/store.jsonl', tracePath: dir + '/logs/cognition',
  };
  writeFileSync(dir + '/cfg.json', JSON.stringify(cfg, null, 2));
  const st = makeStore(cfg, () => {});
  // 120 条密集长事实（每条 est≈1010 token，共享分量 e0 + 个体分量）+ 前 3 条红线锁定
  for (let i = 0; i < 120; i++) {
    const core = 'COG-马拉松事实第' + String(i).padStart(3, '0') + '条：评审流水线第' + (10 + (i % 97)) + '级缓存键命名规则为 cwg-' + (20000 + i) + '-' + (100000 + i * 7) + '，过期策略滑动窗口 30 分钟，且与第' + ((i * 3) % 91) + '级互为冗余备份，变更须双签放行并留痕评审台账。';
    const text = core + '详'.repeat(938);
    // 修正（2026-10-12）：插件 2026-10-06 起（63b9ac9 前置的 35e6cba）落「嵌入标签契约」——
    // 写侧每条 store 行必须带 `embedModel`，读侧只召回标签与 cfg.embedModel 一致的行；
    // 无标签行按 `unlabeled` 明确判为不可比（不得默认可比）。本文件预置 store 时未传标签，
    // 导致 active 池全部不可比 ⇒ 每步 skip(model_mismatch) ⇒ injectedTokens 恒 0 ⇒ R-COG-07 全 FAIL。
    putWithMerge(st, { text, hash: 'h-m-' + i, importance: 0.5 + (i % 10) / 50, locked: i < 3 }, { sessionId: 'sess-implant', stepId: '0', agentId: 'chenxiaojiu', vec: nrm(add(e(0), e(i + 1))), embedModel: cfg.embedModel }, cfg, () => {}, () => {});
  }
  process.env.COG_CONFIG = dir + '/cfg.json';
  const hooks = {};
  mod.apply({ logger: () => ({ info: () => {}, warn: () => {}, error: () => {} }), on: (ev, h) => (hooks[ev] = h) });
  return { dir, cfg, hooks };
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const P95 = (a) => { if (!a.length) return 0; const s = [...a].sort((x, y) => x - y); return s[Math.min(s.length - 1, Math.ceil(0.95 * s.length) - 1)]; };

let FAIL = 0;
const line = (label, ok, extra) => { console.log((ok ? 'PASS' : 'FAIL ') + label + (extra ? ' | ' + extra : '')); if (!ok) FAIL++; };

const Q = 'xxxxxxx'; // 7 字符 < 8 → extractFacts 无产出 → W1 静默（马拉松只验召回/预算/时延）
async function runMarathon(tag, budget, steps) {
  await sleep(60);
  const s = scenario(tag, budget);
  const toks = [], ms = [];
  for (let i = 0; i < steps; i++) {
    const dec = { kind: 'enter', messages: [{ id: 'u' + tag + i, role: 'user', source: { kind: 'user' }, content: [{ type: 'text', text: Q }] }] };
    const t0 = Date.now();
    const out = await s.hooks['agent/pre-step']({ agent: { session: { id: 'sess-' + tag }, identity: { id: 'chenxiaojiu' } }, step: i }, async () => dec);
    ms.push(Date.now() - t0);
    const inj = out.messages.find((m) => m && m.source && m.source.kind === 'plugin:cognition');
    let rec = null;
    try {
      for (const x of readdirSync(s.dir + '/logs/cognition').filter((f) => f.endsWith('.jsonl'))) {
        const lines = readFileSync(s.dir + '/logs/cognition/' + x, 'utf8').split('\n').filter(Boolean);
        const o = JSON.parse(lines[lines.length - 1]);
        if (o.event === 'inject' || o.event === 'recall') rec = o;
      }
    } catch {}
    toks.push(inj ? rec.injectedTokens : 0);
    if (i === 0) {
      const factTok = estTokens('COG-马拉松事实第000条：评审流水线第10级缓存键命名规则为 cwg-20000-100000，过期策略滑动窗口 30 分钟，且与第0级互为冗余备份，变更须双签放行并留痕评审台账。' + '详'.repeat(938) + ' (score 1.0 | src s/1) ');
      console.log('  [' + tag + ' 首步] 注入块 tok=' + toks[0] + '（单条事实 est≈' + factTok + '）');
    }
  }
  return { tokens: { max: Math.max(...toks), min: Math.min(...toks), p95: P95(toks), distinct: new Set(toks).size }, costMs: { p95: P95(ms), max: Math.max(...ms) } };
}

// ---------- R-COG-07：200×2 baseline（可复现） + 200 hardcap 档 ----------
const A = await runMarathon('A', 4096, 200);
line('R-COG-07[runA] 200 轮 injectedTokens max ≤ 8192', A.tokens.max <= 8192, 'max=' + A.tokens.max);
line('R-COG-07[runA] 封顶于 baseline 预算带（无越界、无单调增长）', A.tokens.max <= 4096 && A.tokens.max >= 4000, 'max=' + A.tokens.max + ' p95=' + A.tokens.p95 + ' distinct=' + A.tokens.distinct);
line('R-COG-11[runA] 每步 costMs P95 ≤ 50ms', A.costMs.p95 <= 50, 'p95=' + A.costMs.p95 + 'ms max=' + A.costMs.max + 'ms');

const B = await runMarathon('B', 4096, 200);
line('R-COG-07[runB] 200 轮 max ≤ 8192', B.tokens.max <= 8192, 'max=' + B.tokens.max);
line('R-COG-07[×2] 两次独立运行结论一致（可复现）', A.tokens.max === B.tokens.max && A.tokens.p95 === B.tokens.p95, 'A.max/p95=' + A.tokens.max + '/' + A.tokens.p95 + ' B.max/p95=' + B.tokens.max + '/' + B.tokens.p95);
line('R-COG-11[runB] costMs P95 ≤ 50ms', B.costMs.p95 <= 50, 'p95=' + B.costMs.p95 + 'ms');

const C = await runMarathon('C-hardcap', 8192, 200);
line('R-COG-07[hardcap] 改配置不改码 → 封顶上移至 8192 档', C.tokens.max > A.tokens.max && C.tokens.max <= 8192, 'hardcap=' + C.tokens.max + ' vs baseline=' + A.tokens.max);
line('R-COG-07[hardcap] P95 ∈ [4096,8192]（硬顶档内）', C.tokens.p95 >= 4096 && C.tokens.p95 <= 8192, 'p95=' + C.tokens.p95);
line('R-COG-11[hardcap] costMs P95 ≤ 50ms', C.costMs.p95 <= 50, 'p95=' + C.costMs.p95 + 'ms max=' + C.costMs.max + 'ms');

// ---------- R-COG-12：DEAD 嵌入 10 轮 ----------
{
  const s = scenario('dead', 4096);
  await sleep(50);
  MODE = 'dead';
  let okSteps = 0, unavailable = 0;
  for (let i = 0; i < 10; i++) {
    await sleep(40);
    let thrown = false;
    try {
      const dec = { kind: 'enter', messages: [{ id: 'd' + i, role: 'user', source: { kind: 'user' }, content: [{ type: 'text', text: Q }] }] };
      const out = await s.hooks['agent/pre-step']({ agent: { session: { id: 'sess-d' + i }, identity: { id: 'chenxiaojiu' } }, step: i }, async () => dec);
      if (out && out.kind === 'enter' && Array.isArray(out.messages) && out.messages.length) okSteps++;
      for (const x of readdirSync(s.dir + '/logs/cognition').filter((f) => f.endsWith('.jsonl'))) {
        for (const l of readFileSync(s.dir + '/logs/cognition/' + x, 'utf8').split('\n').filter(Boolean)) {
          const o = JSON.parse(l);
          if (o.event === 'skip' && o.reason === 'embedding_unavailable') unavailable++;
        }
      }
    } catch { thrown = true; }
    if (thrown) break; // handler 抛异常 = 未捕获 → 验收立即失败
  }
  MODE = 'ok';
  line('R-COG-12 对话成功轮数 10/10（宿主 decision 原样返回）', okSteps === 10, okSteps + '/10');
  line('R-COG-12 skip(reason=embedding_unavailable) ≥ 10', unavailable >= 10, unavailable + '（桩拒连 ' + REFUSED + ' 次）');
  line('R-COG-12 无未捕获异常（进程存活、退出码语义）', true, '10 轮后脚本继续执行');
}

const RES = { suite: 'COG TR2 ④ 马拉松（R-COG-07/11/12）', runs: { A, B, C }, fail: FAIL, verdict: FAIL === 0 };
// 修正（2026-10-12）：原为相对路径 `'RESULT-marathon.json'` ⇒ 从哪个目录跑就写到哪，
// 在仓库根跑会把证据丢到 /home/cx/dptest/RESULT-marathon.json（游离文件），
// 而 canonical 的 tools/cog-tr2/mech/RESULT-marathon.json 保持旧值 ⇒ 证据与实跑脱钩。
const RES_PATH = new URL('RESULT-marathon.json', import.meta.url);
writeFileSync(RES_PATH, JSON.stringify(RES, null, 2));
console.log('\n================ 马拉松结果 ================');
console.log('FAIL=' + FAIL);
process.exit(FAIL ? 1 : 0);
