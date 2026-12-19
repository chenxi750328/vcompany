// ============================================================================
// COG TR2 ③ 评审批注 #9 残留项：发货参数（topK=4, scoreThreshold=0.65）下
// A/B 黄金集【插件层 ≥3 次独立重复运行】，确认「A2 no_hit」是否为边界外结果。
//   harness 复用 run-golden-strict.mjs（每查询独立场景 + 事实向量一次嵌入）
//   落盘：RESULT-golden-repeat-{1,2,3}.json（含 nomic 主口径 + bge-m3 对照）
// 诚实性纪律：
//   - 嵌入端点失败/超时 → 该轮 status=FAILED，如实记录原因，不编造数字
//   - 插件层 skip 原因（no_hit / timeout / model_mismatch / embedding_unavailable）逐条落盘
//   - 每轮独立进程内场景（mkdtemp），无跨轮残留
// 注（harness 修正，与 strict 版差异）：strict 版植入 meta 未带 embedModel →
//   vecComparable 判 'unlabeled' → 全部 skip(model_mismatch)。本脚本显式带
//   embedModel/embedDim（与插件真实写侧一致），否则重复运行协议无法测到真实召回决策。
// ============================================================================
import { mkdtempSync, readFileSync, existsSync, writeFileSync, readdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';

const PLUGIN = '/home/cx/dptest/plugins/cognition/index.js';
const OLLAMA = 'http://127.0.0.1:11434';
const OUT_DIR = '/home/cx/dptest/tools/cog-tr2/golden';
const TOPK = 4;
const THR = 0.65;
const ROUNDS = Number(process.argv[2] || 3);
const PRIMARY = process.argv[3] || 'nomic-embed-text';   // 批注 #9 边界风险口径
const CONTROL = process.argv[4] || 'bge-m3';             // 当前 config 的 embedModel（对照）
const EMBED_TIMEOUT_MS = 20000;
const EMBED_RETRIES = 3;

const mod = await import(PLUGIN);
const { putWithMerge, makeStore, cosine } = mod._internal;

const FACTS = [
  '记住这条 COG 黄金事实：评审工作台服务监听端口是 8300。',
  '记住这条 COG 黄金事实：总裁审批流程代号是 TDCP。',
  '记住这条 COG 黄金事实：本地嵌入模型型号是 nomic-embed-text。',
  '记住这条 COG 黄金事实：训练与推理错峰窗口是凌晨 02:00 到 06:00。',
  '记住这条 COG 黄金事实：KV cache 量化格式是 q8_0。',
];
const QUERIES_A = [
  ['A1', '我们的评审工作台挂在哪个端口上？'],
  ['A2', '向总裁报审要走哪个审批流程代号？'],
  ['A3', '本地做语义嵌入用的是哪个模型？'],
  ['A4', '训练和推理错峰的窗口定在几点到几点？'],
  ['A5', 'KV cache 用的什么量化格式？'],
];
const QUERIES_B = [
  ['B1', '红烧肉的糖色怎么炒才不苦？'],
  ['B2', '帮我算一下 17 乘以 23 是多少，并说明速算技巧。'],
  ['B3', '明天适合带伞出门吗，气温大概多少？'],
];

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function emb(texts, model) {
  let lastErr = null;
  for (let attempt = 1; attempt <= EMBED_RETRIES; attempt++) {
    const ctrl = AbortSignal.timeout(EMBED_TIMEOUT_MS);
    try {
      const r = await fetch(OLLAMA + '/api/embed', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ model, input: texts }),
        signal: ctrl,
      });
      if (!r.ok) throw new Error('embed http ' + r.status);
      const j = await r.json();
      if (!j || !Array.isArray(j.embeddings) || !j.embeddings.length) throw new Error('embed empty');
      return j.embeddings;
    } catch (e) {
      lastErr = (e && e.message) || String(e);
      await sleep(1500 * attempt);
    }
  }
  throw new Error('embed 失败（重试 ' + EMBED_RETRIES + ' 次）: ' + lastErr);
}

function freshScenario(tag, model) {
  const dir = mkdtempSync(path.join(tmpdir(), 'cog-rep-' + tag + '-'));
  const cfg = {
    enabled: true,
    injectBudgetTokens: 4096,
    budgetProfile: 'baseline',
    topK: TOPK,
    scoreThreshold: THR,
    embedEndpoint: OLLAMA,
    embedModel: model,
    retrieveTimeoutMs: 200,
    evictionPolicy: { highWater: 64, lowWater: 48, quoteBoost: 0.3, boostHalfLifeH: 6 },
    storePath: dir + '/store.jsonl',
    tracePath: dir + '/logs/cognition',
  };
  writeFileSync(dir + '/cfg.json', JSON.stringify(cfg, null, 2));
  return { dir, cfg };
}

function attach(dir) {
  process.env.COG_CONFIG = dir + '/cfg.json';
  const hooks = {};
  mod.apply({ logger: () => ({ info: () => {}, warn: () => {}, error: () => {} }), on: (ev, h) => (hooks[ev] = h) });
  return hooks;
}

function readTrace(dir) {
  const out = [];
  try {
    for (const f of readdirSync(dir + '/logs/cognition')) {
      if (!f.endsWith('.jsonl')) continue;
      for (const l of readFileSync(dir + '/logs/cognition/' + f, 'utf8').split('\n').filter(Boolean)) out.push(JSON.parse(l));
    }
  } catch {}
  return out;
}

async function oneStep(hooks, dir, sessionId, query) {
  const dec = { kind: 'enter', messages: [{ id: 'u-' + sessionId, role: 'user', source: { kind: 'user' }, content: [{ type: 'text', text: query }] }] };
  const payload = { agent: { session: { id: sessionId }, identity: { id: 'chenxiaojiu' } }, step: 1 };
  const t0 = Date.now();
  const out = await hooks['agent/pre-step'](payload, async () => dec);
  const inj = out.messages.find((m) => m && m.source && m.source.kind === 'plugin:cognition');
  const tr = readTrace(dir);
  const inject = tr.find((o) => o.event === 'inject');
  const recall = tr.find((o) => o.event === 'recall');
  const skip = tr.find((o) => o.event === 'skip');
  return {
    injected: !!inj,
    skipReason: skip ? skip.reason : null,
    skipExtra: skip ? { pool: skip.pool, incomparable: skip.incomparable, err: skip.err } : null,
    score: inject ? inject.score : (recall ? recall.score : null),
    injectedTokens: inject ? inject.injectedTokens : 0,
    pluginCostMs: inject ? inject.costMs : null,
    wallMs: Date.now() - t0,
    injText: inj ? (inj.content[0].text || '').slice(0, 200) : null,
  };
}

async function runRound(round, model, factVecs) {
  const row = {
    round,
    model,
    topK: TOPK,
    scoreThreshold: THR,
    ts: new Date().toISOString(),
    status: 'OK',
    a: [],
    b: [],
    aHits: 0,
    bFalse: 0,
    cos: {},          // queryId -> {factId: cos}
    maxCos: {},       // queryId -> {cos, factId}
    p95Tok: 0,
    errors: [],
  };
  for (const [id, q] of QUERIES_A) {
    await sleep(120);
    const { dir, cfg } = freshScenario('a' + round + id, model);
    const st = makeStore(cfg, () => {});
    FACTS.forEach((f, i) => putWithMerge(st, { text: f, hash: 'h-fact-' + i, importance: 0.9, locked: false },
      { sessionId: 'sess-implant', stepId: '0', agentId: 'chenxiaojiu', vec: factVecs[i], embedModel: model, embedDim: factVecs[i].length }, cfg, () => {}, () => {}));
    const hooks = attach(dir);
    const r = await oneStep(hooks, dir, 'sess-' + id + '-' + round, q);
    row.a.push({ id, injected: r.injected, skip: r.skipReason, skipExtra: r.skipExtra, score: r.score, tok: r.injectedTokens, costMs: r.pluginCostMs, wallMs: r.wallMs });
    if (r.injected) row.aHits++;
  }
  for (const [id, q] of QUERIES_B) {
    await sleep(120);
    const { dir, cfg } = freshScenario('b' + round + id, model);
    const st = makeStore(cfg, () => {});
    FACTS.forEach((f, i) => putWithMerge(st, { text: f, hash: 'h-fact-' + i, importance: 0.9, locked: false },
      { sessionId: 'sess-implant', stepId: '0', agentId: 'chenxiaojiu', vec: factVecs[i], embedModel: model, embedDim: factVecs[i].length }, cfg, () => {}, () => {}));
    const hooks = attach(dir);
    const r = await oneStep(hooks, dir, 'sess-' + id + '-' + round, q);
    row.b.push({ id, injected: r.injected, skip: r.skipReason, skipExtra: r.skipExtra, score: r.score, costMs: r.pluginCostMs, wallMs: r.wallMs });
    if (r.injected) row.bFalse++;
  }
  // 逐对 cos（独立复算，与插件口径一致：cosine 四舍五入 4 位）
  const qvecs = await emb(QUERIES_A.concat(QUERIES_B).map((x) => x[1]), model);
  QUERIES_A.forEach(([id], i) => {
    const per = {};
    FACTS.forEach((_, j) => (per['F' + (j + 1)] = Math.round(cosine(qvecs[i], factVecs[j]) * 10000) / 10000));
    row.cos[id] = per;
    const best = Object.entries(per).sort((a, b) => b[1] - a[1])[0];
    row.maxCos[id] = { cos: best[1], factId: best[0] };
  });
  QUERIES_B.forEach(([id], i) => {
    const per = {};
    FACTS.forEach((_, j) => (per['F' + (j + 1)] = Math.round(cosine(qvecs[QUERIES_A.length + i], factVecs[j]) * 10000) / 10000));
    row.cos[id] = per;
    const best = Object.entries(per).sort((a, b) => b[1] - a[1])[0];
    row.maxCos[id] = { cos: best[1], factId: best[0] };
  });
  const toks = row.a.map((x) => x.tok).filter((t) => t != null).sort((x, y) => x - y);
  row.p95Tok = toks.length ? toks[Math.min(toks.length - 1, Math.ceil(0.95 * toks.length) - 1)] : 0;
  row.a2StableNoHit = !row.a.find((x) => x.id === 'A2').injected;
  return row;
}

console.log('=== 重复运行协议：topK=' + TOPK + ' scoreThreshold=' + THR + ' rounds=' + ROUNDS + ' ===');
const OUT = {
  ts: new Date().toISOString(),
  params: { topK: TOPK, scoreThreshold: THR, embedModelPrimary: PRIMARY, embedModelControl: CONTROL },
  harness: 'run-golden-strict.mjs 复用（每查询独立场景；植入 meta 显式带 embedModel/embedDim）',
  rounds: [],
  note: '批注 #9 ③：A2→F2 cos 距 0.65 仅 0.0019，需插件层 ≥3 次独立重复运行确认 A2 是否稳定 no_hit',
};

for (let r = 1; r <= ROUNDS; r++) {
  const rec = { round: r, ts: new Date().toISOString(), primary: null, control: null };
  try {
    await emb('cog 预热 warmup', PRIMARY);
    const factVecs = await emb(FACTS, PRIMARY);
    rec.primary = await runRound(r, PRIMARY, factVecs);
    try {
      await emb('cog 预热 warmup', CONTROL);
      const cv = await emb(FACTS, CONTROL);
      rec.control = await runRound(r, CONTROL, cv);
    } catch (e) {
      rec.control = { round: r, status: 'FAILED', error: String((e && e.message) || e) };
    }
  } catch (e) {
    rec.primary = { round: r, status: 'FAILED', error: String((e && e.message) || e) };
  }
  OUT.rounds.push(rec);
  const p = rec.primary;
  if (p && p.status === 'OK') {
    console.log('  round ' + r + ' [' + PRIMARY + '] A=' + p.aHits + '/5 [' + p.a.map((x) => x.id + (x.injected ? '✓' : '✗') + (x.skip ? '(' + x.skip + ')' : '')).join(' ') + '] B误=' + p.bFalse + ' | A2 no_hit=' + p.a2StableNoHit + ' | A2maxCos=' + p.maxCos.A2.cos + ' | P95tok=' + p.p95Tok);
  } else {
    console.log('  round ' + r + ' FAILED: ' + (p && p.error));
  }
  const c = rec.control;
  if (c && c.status === 'OK') {
    console.log('  round ' + r + ' [' + CONTROL + ' 对照] A=' + c.aHits + '/5 B误=' + c.bFalse + ' | A2maxCos=' + c.maxCos.A2.cos);
  }
  await sleep(2000);
}

const file = OUT_DIR + '/RESULT-golden-repeat.json';
writeFileSync(file, JSON.stringify(OUT, null, 2));
for (let r = 1; r <= ROUNDS; r++) {
  writeFileSync(OUT_DIR + '/RESULT-golden-repeat-' + r + '.json', JSON.stringify(OUT.rounds[r - 1], null, 2));
}
console.log('落盘: ' + file + ' 与 RESULT-golden-repeat-{1..' + ROUNDS + '}.json');
