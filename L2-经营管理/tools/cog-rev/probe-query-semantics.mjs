// WO-REV-检索语义定义 · 复算探针（拟答复草稿的证据件）
// 目的：用真实插件代码路径（plugins/cognition/index.js _internal.retrieve）
//       回答「query 到底是精确匹配 / 语义检索 / 知识图谱」，并复算
//       「无向量行」「跨嵌入模型行」在检索中的真实行为。
// 复算命令：
//   node /home/cx/dptest/tools/cog-rev/probe-query-semantics.mjs
import { _internal } from '/home/cx/dptest/plugins/cognition/index.js';
import { writeFileSync } from 'node:fs';

const MODEL = 'bge-m3';
const ENDPOINT = 'http://127.0.0.1:11434';

async function embed(texts, model = MODEL) {
  const r = await fetch(ENDPOINT + '/api/embed', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ model, input: texts }),
  });
  if (!r.ok) throw new Error('embed http ' + r.status);
  return (await r.json()).embeddings;
}

const rows = [
  // 语义改写型：字面零重叠，语义相关
  { op: 'put', eventId: 'R1', sessionId: 's1', stepId: '1', text: '评审工作台服务监听端口是 8300。', importance: 0.8, createdAt: '2026-10-09T00:00:00Z', state: 'active', locked: false, origin: 'user', agentId: 'chenxiaojiu' },
  // 关键词陷阱型：字面含「端口 8300」，语义无关
  { op: 'put', eventId: 'R2', sessionId: 's2', stepId: '1', text: '端口 8300 那台机器风扇噪音很大，需要清理。', importance: 0.5, createdAt: '2026-10-09T00:00:01Z', state: 'active', locked: false, origin: 'user', agentId: 'chenxiaojiu' },
  // 手工注入但无向量（外部知识库直接写 JSONL 的现实形态）
  { op: 'put', eventId: 'R3', sessionId: 'kb', stepId: '0', text: '外部知识库条目：评审工作台服务监听端口是 8300。', importance: 0.9, createdAt: '2026-10-09T00:00:02Z', state: 'active', locked: true, origin: 'kb', agentId: 'chenxiaojiu' },
  // 跨嵌入模型存量行（批注 #10 口径）
  { op: 'put', eventId: 'R4', sessionId: 's3', stepId: '1', text: '评审工作台服务监听端口是 8300。', importance: 0.7, createdAt: '2026-10-09T00:00:03Z', state: 'active', locked: false, origin: 'user', agentId: 'chenxiaojiu', embedModel: 'nomic-embed-text', embedDim: 768, vec: new Array(768).fill(0.01) },
];

// 给 R1/R2 补当前模型向量（模拟自动注入路径），R3 故意不补向量
const texts = [rows[0].text, rows[1].text];
const vecs = await embed(texts, MODEL);
rows[0].vec = vecs[0]; rows[0].embedModel = MODEL; rows[0].embedDim = vecs[0].length;
rows[1].vec = vecs[1]; rows[1].embedModel = MODEL; rows[1].embedDim = vecs[1].length;

const storePath = '/home/cx/dptest/tools/cog-rev/probe-store.jsonl';
writeFileSync(storePath, rows.map((r) => JSON.stringify(r)).join('\n') + '\n');

const cfg = { enabled: true, topK: 4, scoreThreshold: 0.65, embedEndpoint: ENDPOINT, embedModel: MODEL, retrieveTimeoutMs: 200, storePath, injectBudgetTokens: 4096, budgetProfile: 'baseline', evictionPolicy: { highWater: 64, lowWater: 48, quoteBoost: 0.3, boostHalfLifeH: 6 }, tracePath: '/home/cx/dptest/tools/cog-rev/probe-trace', noHitHintThreshold: 3, noHitHintEnabled: true };

const store = _internal.makeStore(cfg, (lvl, m) => console.log('[store]', lvl, m));

const queries = [
  ['Q1 语义改写（字面零重叠）', '我们的评审工作台挂在哪个端口上？'],
  ['Q2 字面精确（query 与事实文本完全一致）', '评审工作台服务监听端口是 8300。'],
  ['Q3 无关话题', '红烧肉的糖色怎么炒才不苦？'],
];

console.log('=== 检索语义复算（真实 retrieve 代码路径，topK=4 thr=0.65 model=' + MODEL + '） ===');
for (const [label, q] of queries) {
  const qv = (await embed([q], MODEL))[0];
  const res = _internal.retrieve(store, qv, cfg, null);
  console.log('\n' + label + ' | query=' + q);
  console.log('  candidates=' + res.candidates + ' pool=' + res.pool + ' incomparable=' + res.incomparable + ' skipped=' + JSON.stringify(res.skipped));
  for (const h of res.hits) console.log('  HIT ' + h.memoryId + ' score=' + h.score + ' text=' + h.text.slice(0, 40));
  if (!res.hits.length) console.log('  HIT (none)');
  // 精确匹配对照：字面 substring 命中数
  const exact = store.active().filter((r) => r.text.includes(q) || q.includes(r.text)).length;
  console.log('  字面 substring 精确命中（若走精确匹配）= ' + exact);
}
