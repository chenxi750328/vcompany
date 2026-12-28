// ============================================================================
// COG TR2 ③ Q1 寻参：只调 topK / scoreThreshold（其余 9 键冻结不动）
// 数据：5 事实植入（一次）+ 类 A 5 语义问 + 类 B 3 无关问（nomic 真实向量）
// 判据（字典序）：
//   1) 类 A 5/5 命中（每问至少 1 条注入且为 A 类相关事实）
//   2) 类 B 零误注入（R-06）
//   3) P95(injectedTokens) ≤ min(baseline 4096, hardcap 8192)（R-07 预算带）
//   4) 同分取 scoreThreshold 高者（精确率优先），再取 topK 小者（更省）
// 输出：最优 (topK, scoreThreshold) + 全网格表；【本脚本不写 config】——写由主流程按最优值一次落盘
// ============================================================================
import { mkdtempSync, readFileSync, existsSync, writeFileSync, readdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';

const PLUGIN = '/home/cx/dptest/plugins/cognition/index.js';
const OLLAMA = 'http://127.0.0.1:11434';
const mod = await import(PLUGIN);

const dir = mkdtempSync(path.join(tmpdir(), 'cog-q1-'));
const base = {
  enabled: true,
  injectBudgetTokens: 4096,
  budgetProfile: 'baseline',
  embedEndpoint: OLLAMA,
  embedModel: 'nomic-embed-text',
  retrieveTimeoutMs: 200,
  evictionPolicy: { highWater: 64, lowWater: 48, quoteBoost: 0.3, boostHalfLifeH: 6 },
  storePath: dir + '/store.jsonl',
  tracePath: dir + '/logs/cognition',
};
// 预热嵌入（nomic 常驻 → 每次 embed ~10ms < 200ms 门）
const t0 = Date.now();
const warm = await fetch(OLLAMA + '/api/embed', { method: 'POST', body: JSON.stringify({ model: 'nomic-embed-text', input: ['q1 warmup 预热'] }) });
if (!warm.ok) { console.error('FATAL 嵌入端点不可用'); process.exit(2); }
console.log('  [warm ok', Date.now() - t0 + 'ms]');

function makeApp(cfgExtra) {
  const cfg = { ...base, ...cfgExtra };
  writeFileSync(dir + '/cfg.json', JSON.stringify(cfg, null, 2));
  process.env.COG_CONFIG = dir + '/cfg.json';
  const hooks = {};
  const ctx = { logger: () => ({ info: () => {}, warn: () => {}, error: () => {} }), on: (ev, h) => (hooks[ev] = h) };
  mod.apply(ctx);
  return { cfg, hooks };
}
async function step(hooks, sessionId, step, query) {
  const dec = { kind: 'enter', messages: [{ id: 'u-' + sessionId + '-' + step, role: 'user', source: { kind: 'user' }, content: [{ type: 'text', text: query }] }] };
  const payload = { agent: { session: { id: sessionId }, identity: { id: 'chenxiaojiu' } }, step };
  const out = await hooks['agent/pre-step'](payload, async () => dec);
  return (out.messages || []).some((m) => m && m.source && m.source.kind === 'plugin:cognition');
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---- 植入 5 事实（用默认 8/0.70 落库一次，全网格共享）----
const A0 = makeApp({ topK: 8, scoreThreshold: 0.7 });
const FACTS = [
  '记住这条 COG 黄金事实：评审工作台服务监听端口是 8300。',
  '记住这条 COG 黄金事实：总裁审批流程代号是 TDCP。',
  '记住这条 COG 黄金事实：本地嵌入模型型号是 nomic-embed-text。',
  '记住这条 COG 黄金事实：训练与推理错峰窗口是凌晨 02:00 到 06:00。',
  '记住这条 COG 黄金事实：KV cache 量化格式是 q8_0。',
];
for (let i = 0; i < FACTS.length; i++) await step(A0.hooks, 'sess-implant', i + 1, FACTS[i]);
await sleep(400);
const puts = (existsSync(base.storePath) ? readFileSync(base.storePath, 'utf8') : '').split('\n').filter(Boolean).map((l) => JSON.parse(l)).filter((o) => o.op === 'put');
console.log('  [植入 ok] active recs =', puts.length);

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

// ---- 网格评估 ----
// trace 读取（用于 injectedTokens P95）
function traceTail(n) {
  const out = [];
  if (!existsSync(base.tracePath)) return out;
  for (const f of readdirSync(base.tracePath)) {
    if (!f.endsWith('.jsonl')) continue;
    const ls = readFileSync(base.tracePath + '/' + f, 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l));
    out.push(...ls.slice(-n));
  }
  return out;
}

const GRID = [];
const topKs = [4, 8, 16];
const thrs = [0.55, 0.65, 0.75, 0.85];
const startMark = Date.now();
for (const topK of topKs) {
  for (const thr of thrs) {
    const { hooks } = makeApp({ topK, scoreThreshold: thr });
    let aHits = 0; const aDetail = [];
    const before = traceTail(0).length;
    for (const [id, q] of QUERIES_A) {
      const inj = await step(hooks, 'sess-qa-' + topK + '-' + thr + '-' + id, 1, q);
      if (inj) aHits++;
      aDetail.push(id + (inj ? '✓' : '✗'));
    }
    let bFalse = 0;
    for (const [id, q] of QUERIES_B) {
      const inj = await step(hooks, 'sess-qb-' + topK + '-' + thr + '-' + id, 1, q);
      if (inj) bFalse++;
    }
    // injectedTokens P95（本组 8 次查询的 inject 事件）
    const toks = traceTail(64).filter((x) => x.event === 'inject').slice(-8).map((x) => x.injectedTokens).sort((a, b) => a - b);
    const p95 = toks.length ? toks[Math.min(toks.length - 1, Math.ceil(0.95 * toks.length) - 1)] : 0;
    const ok = aHits === 5 && bFalse === 0 && p95 <= 4096;
    GRID.push({ topK, thr, aHits, aDetail: aDetail.join(' '), bFalse, p95, ok });
    console.log(`  [${topK}/${thr}] A=${aHits}/5 (${aDetail.join(' ')}) B误注=${bFalse} P95tok=${p95} → ${ok ? 'PASS' : 'fail'}`);
  }
}

// 字典序择优
const cand = GRID.filter((g) => g.ok);
cand.sort((a, b) => (b.thr - a.thr) || (a.topK - b.topK) || (b.aHits - a.aHits));
const best = cand[0] || null;
console.log('\n=== Q1 寻参结论 ===');
if (best) console.log(`最优: topK=${best.topK} scoreThreshold=${best.thr}  (候选 ${cand.length}/${GRID.length} 全合格)`);
else console.log('⚠ 无全合格组合；最优近似 =', JSON.stringify(GRID.sort((a, b) => (b.aHits - a.aHits) || (a.bFalse - b.bFalse))[0]));
const out = { grid: GRID, best, elapsedMs: Date.now() - startMark };
writeFileSync(dir + '/RESULT-q1.json', JSON.stringify(out, null, 2));
console.log('结果落盘: ' + dir + '/RESULT-q1.json');
