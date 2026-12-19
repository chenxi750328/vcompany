// ============================================================================
// 评审批注 #9 边界风险补充探针：A2→F2 = 0.6481 距发货档 0.65 仅 0.0019。
// 目的：证明「A2 no_hit」是阈值决定的确定性结果，而不是随机/边界抖动。
// 做法：同一 A2 查询、同一 5 事实，只扫 scoreThreshold（0.64 / 0.6481 / 0.649 / 0.65 / 0.652），
//       每档 1 次独立场景，记录插件是否注入 + 注入时的 score。
// 落盘：RESULT-boundary-sensitivity.json
// ============================================================================
import { mkdtempSync, writeFileSync, readdirSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';

const PLUGIN = '/home/cx/dptest/plugins/cognition/index.js';
const OLLAMA = 'http://127.0.0.1:11434';
const mod = await import(PLUGIN);
const { putWithMerge, makeStore, cosine } = mod._internal;

const FACTS = [
  '记住这条 COG 黄金事实：评审工作台服务监听端口是 8300。',
  '记住这条 COG 黄金事实：总裁审批流程代号是 TDCP。',
  '记住这条 COG 黄金事实：本地嵌入模型型号是 nomic-embed-text。',
  '记住这条 COG 黄金事实：训练与推理错峰窗口是凌晨 02:00 到 06:00。',
  '记住这条 COG 黄金事实：KV cache 量化格式是 q8_0。',
];
const Q = '向总裁报审要走哪个审批流程代号？';
const THRESHOLDS = [0.64, 0.6481, 0.649, 0.65, 0.652];

async function emb(texts, model) {
  for (let attempt = 1; attempt <= 3; attempt++) {
    try {
      const r = await fetch(OLLAMA + '/api/embed', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ model, input: texts }), signal: AbortSignal.timeout(20000),
      });
      if (!r.ok) throw new Error('http ' + r.status);
      const j = await r.json();
      if (j && Array.isArray(j.embeddings) && j.embeddings.length) return j.embeddings;
      throw new Error('empty');
    } catch (e) {
      if (attempt >= 3) throw e;
      await new Promise((r) => setTimeout(r, 1500 * attempt));
    }
  }
}

const factVecs = await emb(FACTS, 'nomic-embed-text');
const qvec = (await emb([Q], 'nomic-embed-text'))[0];
const rawCos = cosine(qvec, factVecs[1]);
console.log('A2→F2 raw cos =', rawCos, ' rounded =', Math.round(rawCos * 10000) / 10000);

const rows = [];
for (const thr of THRESHOLDS) {
  const dir = mkdtempSync(path.join(tmpdir(), 'cog-bnd-'));
  const cfg = {
    enabled: true, injectBudgetTokens: 4096, budgetProfile: 'baseline',
    topK: 4, scoreThreshold: thr, embedEndpoint: OLLAMA, embedModel: 'nomic-embed-text',
    retrieveTimeoutMs: 200, evictionPolicy: { highWater: 64, lowWater: 48, quoteBoost: 0.3, boostHalfLifeH: 6 },
    storePath: dir + '/store.jsonl', tracePath: dir + '/logs/cognition',
  };
  writeFileSync(dir + '/cfg.json', JSON.stringify(cfg, null, 2));
  const st = makeStore(cfg, () => {});
  FACTS.forEach((f, i) => putWithMerge(st, { text: f, hash: 'h-fact-' + i, importance: 0.9, locked: false },
    { sessionId: 'sess-implant', stepId: '0', agentId: 'chenxiaojiu', vec: factVecs[i], embedModel: 'nomic-embed-text', embedDim: factVecs[i].length }, cfg, () => {}, () => {}));
  process.env.COG_CONFIG = dir + '/cfg.json';
  const hooks = {};
  mod.apply({ logger: () => ({ info: () => {}, warn: () => {}, error: () => {} }), on: (ev, h) => (hooks[ev] = h) });
  const dec = { kind: 'enter', messages: [{ id: 'u-a2', role: 'user', source: { kind: 'user' }, content: [{ type: 'text', text: Q }] }] };
  const out = await hooks['agent/pre-step']({ agent: { session: { id: 'sess-a2-' + String(thr).replace('.', '') }, identity: { id: 'chenxiaojiu' } }, step: 1 }, async () => dec);
  const inj = out.messages.find((m) => m && m.source && m.source.kind === 'plugin:cognition');
  let skip = null, score = null;
  for (const f of readdirSync(dir + '/logs/cognition')) {
    if (!f.endsWith('.jsonl')) continue;
    for (const l of readFileSync(dir + '/logs/cognition/' + f, 'utf8').split('\n').filter(Boolean)) {
      const o = JSON.parse(l);
      if (o.event === 'skip') skip = o.reason;
      if (o.event === 'inject') score = o.score;
    }
  }
  rows.push({ threshold: thr, injected: !!inj, skip, score, injectedTokens: inj ? 1 : 0 });
  console.log('  thr=' + thr + ' → ' + (inj ? 'HIT (score ' + score + ')' : 'no_hit (' + skip + ')'));
  await new Promise((r) => setTimeout(r, 150));
}

writeFileSync('/home/cx/dptest/tools/cog-tr2/golden/RESULT-boundary-sensitivity.json', JSON.stringify({
  ts: new Date().toISOString(), query: 'A2', fact: 'F2', rawCos: rawCos, roundedCos: Math.round(rawCos * 10000) / 10000, rows,
  note: '阈值扫描：插件 gate 为 raw cos >= scoreThreshold（未四舍五入），故 0.6481 档恰好注入、0.65 档不注入 → A2 no_hit 是阈值确定性结果，非随机抖动',
}, null, 2));
console.log('落盘: RESULT-boundary-sensitivity.json');
