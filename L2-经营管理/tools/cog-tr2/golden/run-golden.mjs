// ============================================================================
// COG TR2 ③ 黄金集 A/B（真实本地嵌入 nomic-embed-text @11434）
// 类 A：5 条事实植入 → 新会话 5 条语义查询逐条召回（R-02 正向）
// 类 B：3 条无关查询 → 零注入 + skip(no_hit)（R-06 负向）
// 宿主契约与 0.1/0.2 一致：agent/pre-step (payload, next) → {kind:'enter', messages}
// ============================================================================
import { mkdtempSync, readFileSync, existsSync, writeFileSync, readdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';

const PLUGIN = '/home/cx/dptest/plugins/cognition/index.js';
const OLLAMA = 'http://127.0.0.1:11434';
const mod = await import(PLUGIN);

let PASS = 0, FAIL = 0;
const results = [];
function check(id, desc, cond, detail) {
  const ok = !!cond;
  ok ? PASS++ : FAIL++;
  results.push({ id, desc, ok, detail: detail == null ? '' : String(detail) });
  console.log((ok ? '  PASS  ' : '  FAIL  ') + id + '  ' + desc + (detail != null ? '  [' + detail + ']' : ''));
}

const dir = mkdtempSync(path.join(tmpdir(), 'cog-golden-'));
const cfg = {
  enabled: true,
  injectBudgetTokens: 4096,
  budgetProfile: 'baseline',
  topK: 8,
  scoreThreshold: 0.7,
  embedEndpoint: OLLAMA,
  embedModel: 'nomic-embed-text',
  retrieveTimeoutMs: 200,
  evictionPolicy: { highWater: 64, lowWater: 48, quoteBoost: 0.3, boostHalfLifeH: 6 },
  storePath: dir + '/store.jsonl',
  tracePath: dir + '/logs/cognition',
};
writeFileSync(dir + '/cfg.json', JSON.stringify(cfg, null, 2));
process.env.COG_CONFIG = dir + '/cfg.json';

const ctx = {
  logger: () => ({ info: () => {}, warn: () => {}, error: () => {}, debug: () => {} }),
  on: (ev, h) => { hooks[ev] = h; },
};
const hooks = {};
mod.apply(ctx);

async function step(sessionId, step, query) {
  const dec = { kind: 'enter', messages: [{ id: 'u-' + sessionId + '-' + step, role: 'user', source: { kind: 'user' }, content: [{ type: 'text', text: query }] }] };
  const payload = { agent: { session: { id: sessionId }, identity: { id: 'chenxiaojiu' } }, step };
  const out = await hooks['agent/pre-step'](payload, async () => dec);
  return { out, injected: (out.messages || []).some((m) => m && m.source && m.source.kind === 'plugin:cognition') };
}
function traceLines() {
  const files = existsSync(cfg.tracePath) ? readdirSync(cfg.tracePath) : [];
  const out = [];
  for (const f of files) {
    const p = cfg.tracePath + '/' + f;
    if (!f.endsWith('.jsonl')) continue;
    for (const l of readFileSync(p, 'utf8').split('\n').filter(Boolean)) out.push(JSON.parse(l));
  }
  return out;
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---- 前置：嵌入端点热 ----
try {
  const r = await fetch(OLLAMA + '/api/embed', { method: 'POST', body: JSON.stringify({ model: 'nomic-embed-text', input: ['warmup'] }) });
  if (!r.ok) throw new Error('http ' + r.status);
  console.log('  [warmup ok] 嵌入端点可用');
} catch (e) {
  console.error('FATAL: 嵌入端点不可用: ' + e.message);
  process.exit(2);
}

// ===================== 类 A：植入 5 条事实（会话 A1） =====================
const FACTS = [
  '记住这条 COG 黄金事实：评审工作台服务监听端口是 8300。',
  '记住这条 COG 黄金事实：总裁审批流程代号是 TDCP。',
  '记住这条 COG 黄金事实：本地嵌入模型型号是 nomic-embed-text。',
  '记住这条 COG 黄金事实：训练与推理错峰窗口是凌晨 02:00 到 06:00。',
  '记住这条 COG 黄金事实：KV cache 量化格式是 q8_0。',
];
console.log('### 类 A：5 事实植入（会话 A1）');
for (let i = 0; i < FACTS.length; i++) {
  await step('sess-A1', i + 1, FACTS[i]);
}
await sleep(500);
const store = (existsSync(cfg.storePath) ? readFileSync(cfg.storePath, 'utf8') : '').split('\n').filter(Boolean).map((l) => JSON.parse(l));
const activePuts = store.filter((o) => o.op === 'put');
check('G-A1 W1', '5 条事实全部落库（put ≥5）', activePuts.length >= 5, activePuts.length);
const vecs = activePuts.map((o) => o.vec).filter(Boolean);
if (vecs.length) check('G-A2 W1', '落库条携带向量（dim=' + vecs[0].length + '）', vecs.every((v) => v.length === vecs[0].length && v.length > 0));

// ===================== 类 A：新会话 5 条语义查询逐条命中 =====================
console.log('### 类 A：新会话语义召回（5/5 目标）');
const QUERIES = [
  '我们的评审工作台挂在哪个端口上？',
  '向总裁报审要走哪个审批流程代号？',
  '本地做语义嵌入用的是哪个模型？',
  '训练和推理错峰的窗口定在几点到几点？',
  'KV cache 用的什么量化格式？',
];
let hitCount = 0;
const t0t = traceLines().length;
for (let i = 0; i < QUERIES.length; i++) {
  const { injected } = await step('sess-B' + i, 1, QUERIES[i]);
  if (injected) hitCount++;
}
check('G-A3 R-02', '新会话 5 条语义查询全部注入召回（5/5）', hitCount === 5, hitCount + '/5');
const injTr = traceLines().slice(t0t).filter((x) => x.event === 'inject');
check('G-A4 R-05', 'inject 事件四字段齐（sourceSession/score/injectedTokens/query）', injTr.length === 5 && injTr.every((x) => 'sourceSession' in x && 'score' in x && 'injectedTokens' in x && 'query' in x), injTr.length + ' 条');
check('G-A5 R-14', '召回来源均为会话 A1（sourceSession=sess-A1）', injTr.length === 5 && injTr.every((x) => x.sourceSession === 'sess-A1'), JSON.stringify(injTr.map((x) => x.sourceSession)));
check('G-A6 R-07', 'injectedTokens 均 ≤ 4096 预算', injTr.every((x) => x.injectedTokens <= 4096));

// ===================== 类 B：无关查询 → 零注入 + no_hit =====================
console.log('### 类 B：无关查询负向');
const NOISE = [
  '红烧肉的糖色怎么炒才不苦？',
  '帮我算一下 17 乘以 23 是多少，并说明速算技巧。',
  '明天适合带伞出门吗，气温大概多少？',
];
let noiseInject = 0;
const t1t = traceLines().length;
for (const q of NOISE) {
  const { injected } = await step('sess-N', 1, q);
  if (injected) noiseInject++;
}
const noiseTr = traceLines().slice(t1t);
check('G-B1 R-06', '无关查询零注入', noiseInject === 0, noiseInject + '/3 注入');
check('G-B2 R-06', '每条无关查询都有 skip(no_hit) 降级证据', noiseTr.filter((x) => x.event === 'skip' && x.reason === 'no_hit').length >= 3, noiseTr.filter((x) => x.event === 'skip').map((x) => x.reason).join(','));

console.log('\n================ ③ 黄金集 A/B ================');
console.log('PASS=' + PASS + ' FAIL=' + FAIL);
writeFileSync(dir + '/RESULT-golden.json', JSON.stringify({ PASS, FAIL, results }, null, 2));
console.log('结果落盘: ' + dir + '/RESULT-golden.json');
