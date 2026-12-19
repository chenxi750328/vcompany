// ============================================================================
// COG TR2 ③ 黄金集 A/B【严格版】+ Q1 寻参（nomic 冻结，只动 topK/scoreThreshold）
// 严格性：
//   - 每个查询独立：全新 DSH_HOME 等价场景（store 只含 5 事实，无任何查询记录残留）
//   - 事实向量一次嵌入、全场景复用（确定性 + 免 96× 重复嵌入）
//   - 类 A 5 语义问 / 类 B 3 无关问；每问单步
// 寻参判据（字典序，B 零误注入为硬门）：
//   1) 类 B 零注入（R-COG-06 硬门：失败标准「B 注入>0」）
//   2) 类 A 命中数最多（R-COG-02 目标 5/5，受嵌入模型能力上约束）
//   3) P95(injectedTokens) ≤ budget 4096（R-COG-07 硬顶）
//   4) 同分取 scoreThreshold 高者（精确率优先），再取 topK 小者
// 输出 RESULT-golden.json + RESULT-q1.json；【不写 config，主流程一次落盘】
// ============================================================================
import { mkdtempSync, readFileSync, existsSync, writeFileSync, readdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';

const PLUGIN = '/home/cx/dptest/plugins/cognition/index.js';
const OLLAMA = 'http://127.0.0.1:11434';
const mod = await import(PLUGIN);
const { putWithMerge, makeStore } = mod._internal;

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

async function emb(text, timeoutMs = 15000) {
  // TSK-DEL-0481：进程级硬超时——ollama 在重负荷下 hang 时不让 node 进程挂死到「无 RESULT 行」。
  // 这不是功能延迟顶（功能顶仍是插件 retrieveTimeoutMs=200，此处不感知、不动）；且**不重试**。
  const ac = new AbortController();
  const t = setTimeout(() => ac.abort(), timeoutMs);
  try {
    const r = await fetch(OLLAMA + '/api/embed', { method: 'POST', body: JSON.stringify({ model: 'bge-m3', input: [text] }), signal: ac.signal });
    if (!r.ok) throw new Error('embed http ' + r.status);
    const j = await r.json();
    return j.embeddings[0];
  } catch (e) {
    if (e && e.name === 'AbortError') throw new Error('embed timeout(' + timeoutMs + 'ms)');
    throw e;
  } finally {
    clearTimeout(t);
  }
}
// TSK-DEL-0481：RESULT 行统一发射口——行存在性与功能成败解耦（best=null 是诚实 FAIL，不是丢行）
function emitResult(o) {
  console.log('RESULT:' + JSON.stringify({
    best: o.best || null,
    // TSK-DEL-0939（审计 STUCK78 O6）：rows=实际跑过的组合（证据字段回填，CAL-02 可判）。
    // best=null（诚实 FAIL）语义不变；判据/阈值/200ms 顶一律未动。
    rows: Array.isArray(o.rows) ? o.rows : [],
    timeouts: o.timeouts || 0,
    quick: process.argv.includes('--quick'),
    grid: o.grid || 0,
    ...(o.error ? { error: o.error } : {}),
  }));
}
// 预热 + 事实向量一次性
const t0 = Date.now();
let factVecs = [];
try {
  await emb('cog 预热 warmup');
  for (const f of FACTS) factVecs.push(await emb(f));
  console.log('  [warm + 5 事实嵌入 ok]', Date.now() - t0, 'ms;', 'dim=', factVecs[0].length);
} catch (e) {
  // TSK-DEL-0481：嵌入失败 = 诚实失败——RESULT 行仍必须产出（10/10 产出率闸门），交给验收端记 FAIL
  emitResult({ best: null, grid: 0, error: 'embed-failure: ' + ((e && e.message) || String(e)) });
  process.exit(1);
}

// 每查询独立场景：cfg + store（5 事实）
function freshScenario(tag, topK, thr) {
  const dir = mkdtempSync(path.join(tmpdir(), 'cog-' + tag + '-'));
  const cfg = {
    enabled: true,
    injectBudgetTokens: 4096,
    budgetProfile: 'baseline',
    topK, scoreThreshold: thr,
    embedEndpoint: OLLAMA,
    embedModel: 'bge-m3',
    retrieveTimeoutMs: 200,
    evictionPolicy: { highWater: 64, lowWater: 48, quoteBoost: 0.3, boostHalfLifeH: 6 },
    storePath: dir + '/store.jsonl',
    tracePath: dir + '/logs/cognition',
  };
  writeFileSync(dir + '/cfg.json', JSON.stringify(cfg, null, 2));
  // 直接落 5 事实（put 行与插件格式一致；origin=user；stepId=0 表示植入轮）
  // 2026-10-27 修：插件 2026-10-06 起有嵌入标签契约（批注 #10/#11，SR-16/AR-07）——
  // 写侧必须落 embedModel/embedDim，否则读侧 vecComparable 判 unlabeled → skip(model_mismatch)
  // → A 恒 0/5（与并发无关）。原 runner 未带标签，TR3 证据在现插件下不可复跑。
  const st = makeStore(cfg, () => {});
  FACTS.forEach((f, i) => putWithMerge(st, { text: f, hash: 'h-fact-' + i, importance: 0.9, locked: false }, { sessionId: 'sess-implant', stepId: '0', agentId: 'chenxiaojiu', vec: factVecs[i], embedModel: 'bge-m3', embedDim: factVecs[i].length }, cfg, () => {}, () => {}));
  return { dir, cfg };
}
function attach(dir) {
  process.env.COG_CONFIG = dir + '/cfg.json';
  const hooks = {};
  mod.apply({ logger: () => ({ info: () => {}, warn: () => {}, error: () => {} }), on: (ev, h) => (hooks[ev] = h) });
  return hooks;
}
async function oneStep(hooks, dir, sessionId, query) {
  const dec = { kind: 'enter', messages: [{ id: 'u-' + sessionId, role: 'user', source: { kind: 'user' }, content: [{ type: 'text', text: query }] }] };
  const payload = { agent: { session: { id: sessionId }, identity: { id: 'chenxiaojiu' } }, step: 1 };
  const out = await hooks['agent/pre-step'](payload, async () => dec);
  const inj = out.messages.find((m) => m && m.source && m.source.kind === 'plugin:cognition');
  let skip = null, costMs = null;
  try {
    const f = readdirSync(dir + '/logs/cognition').filter((x) => x.endsWith('.jsonl'));
    for (const x of f) for (const l of readFileSync(dir + '/logs/cognition/' + x, 'utf8').split('\n').filter(Boolean)) {
      const o = JSON.parse(l);
      if (o.event === 'skip') { skip = o; }
      if (o.event === 'inject') { costMs = o.costMs; }
    }
  } catch {}
  return { injected: !!inj, inj, skip, costMs };
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const cos = (a, b) => { let d = 0, na = 0, nb = 0; for (let i = 0; i < a.length; i++) { d += a[i] * b[i]; na += a[i] * a[i]; nb += b[i] * b[i]; } return d / ((Math.sqrt(na) * Math.sqrt(nb)) || 1); };

function scenarioFor(tag, topK, thr) {
  const { dir, cfg } = freshScenario(tag, topK, thr);
  return { dir, cfg, hooks: attach(dir) };
}

function computeOk({ bFalse, p95Tok, unknown }) {
  // 硬门：B 零注入 + P95 预算 + 无 timeout 未知样本（跳过 ≠ 通过）
  return bFalse === 0 && p95Tok <= 4096 && (unknown || []).length === 0;
}

if (process.argv.includes('--selftest-timeout')) {
  const normal = { bFalse: 0, p95Tok: 55, unknown: [] };
  const timeout = { bFalse: 0, p95Tok: 55, unknown: [{ kind: 'B', id: 'B1', reason: 'timeout' }] };
  const r = { selftest: 'timeout-scoring', normal: computeOk(normal), withTimeout: computeOk(timeout), expect: { normal: true, withTimeout: false } };
  console.log(JSON.stringify(r));
  process.exit(r.normal === true && r.withTimeout === false ? 0 : 1);
}

async function evalCombo(topK, thr, labelTag) {
  const row = { topK, thr, a: [], b: [], aHits: 0, bFalse: 0, costMsList: [], skipReasons: [], unknown: [] };
  for (const [id, q] of QUERIES_A) {
    await sleep(30);
    const s = scenarioFor('a' + labelTag + id, topK, thr);
    let r;
    try { r = await oneStep(s.hooks, s.dir, 'sess-' + id, q); }
    catch (e) {
      // TSK-DEL-0481：通道异常 = 未执行 ⇒ 记 unknown 继续（skip≠pass 语义不变；不重试）
      row.a.push({ id, injected: false, skip: 'harness-error', tok: null });
      row.skipReasons.push('harness-error');
      row.unknown.push({ kind: 'A', id, reason: 'harness-error: ' + ((e && e.message) || String(e)) });
      continue;
    }
    row.a.push({ id, injected: r.injected, skip: r.skip && r.skip.reason, tok: r.inj ? undefined : undefined });
    if (r.injected) row.aHits++;
    if (r.costMs != null) row.costMsList.push(r.costMs);
    if (r.skip) {
      row.skipReasons.push(r.skip.reason);
      // 硬门判据：timeout 跳过 = 未执行 ⇒ 不可判绿（不许算作"没误注入"）
      if (r.skip.reason === 'timeout') row.unknown.push({ kind: 'A', id, reason: 'timeout' });
    }
    // 注入 token 数（读 inject 事件）
    let toks = 0;
    try {
      const f = readdirSync(s.dir + '/logs/cognition').filter((x) => x.endsWith('.jsonl'));
      for (const x of f) for (const l of readFileSync(s.dir + '/logs/cognition/' + x, 'utf8').split('\n').filter(Boolean)) {
        const o = JSON.parse(l);
        if (o.event === 'inject') toks = o.injectedTokens;
      }
    } catch {}
    row.a[row.a.length - 1].tok = toks;
  }
  for (const [id, q] of QUERIES_B) {
    await sleep(30);
    const s = scenarioFor('b' + labelTag + id, topK, thr);
    let r;
    try { r = await oneStep(s.hooks, s.dir, 'sess-' + id, q); }
    catch (e) {
      // TSK-DEL-0481：通道异常 = 未执行 ⇒ 记 unknown 继续（skip≠pass 语义不变；不重试）
      row.b.push({ id, injected: false, skip: 'harness-error' });
      row.skipReasons.push('harness-error');
      row.unknown.push({ kind: 'B', id, reason: 'harness-error: ' + ((e && e.message) || String(e)) });
      continue;
    }
    row.b.push({ id, injected: r.injected, skip: r.skip && r.skip.reason });
    if (r.injected) row.bFalse++;
    if (r.skip) {
      row.skipReasons.push(r.skip.reason);
      if (r.skip.reason === 'timeout') row.unknown.push({ kind: 'B', id, reason: 'timeout' });
    }
  }
  const toks = row.a.map((x) => x.tok).filter((t) => t != null).sort((a, b) => a - b);
  row.p95Tok = toks.length ? toks[Math.min(toks.length - 1, Math.ceil(0.95 * toks.length) - 1)] : 0;
  row.ok = computeOk(row);
  return row;
}

// ---------- 主执行 ----------
// --quick：只跑验收用 best 组合（topK=4/thr=0.65），供 cog-acceptance 稳态实跑用（控资源）
const QUICK = process.argv.includes('--quick');
console.log('\n=== Q1 寻参网格（B 零注入为硬门）' + (QUICK ? ' [--quick 仅 best 组合]' : '') + ' ===');
const GRID = [];
const COMBOS = QUICK ? [[4, 0.65]] : (() => {
  const out = [];
  for (const topK of [4, 8, 16]) for (const thr of [0.55, 0.65, 0.70, 0.80, 0.85]) out.push([topK, thr]);
  return out;
})();
let gridError = null;
try {
  for (const [topK, thr] of COMBOS) {
      const row = await evalCombo(topK, thr, 'g' + topK + '-' + String(thr).replace('.', ''));
      GRID.push(row);
      console.log(`  topK=${topK} thr=${thr} | A=${row.aHits}/5 [${row.a.map((x) => x.id + (x.injected ? '✓' : '✗')).join(' ')}] B误=${row.bFalse} | P95tok=${row.p95Tok} | unknown=${row.unknown.length}${row.unknown.length ? '[' + row.unknown.map((u) => u.kind + u.id + ':' + u.reason).join(',') + ']' : ''} | ${row.ok ? 'PASS' : 'fail'}`);
  }
} catch (e) {
  // TSK-DEL-0481：网格中途崩溃 = 诚实失败——已跑组合如实保留，RESULT 行仍必须产出
  gridError = 'grid-abort: ' + ((e && e.message) || String(e));
  console.log('  ⚠ 网格中止: ' + gridError);
}
const cand = GRID.filter((g) => g.ok).sort((a, b) => (b.aHits - a.aHits) || (b.thr - a.thr) || (a.topK - b.topK));
const best = cand[0] || null;
// 诊断：阈值-误注矩阵（帮助总裁判嵌入模型问题）
const thrMatrix = {};
for (const g of GRID) thrMatrix['topK=' + g.topK + '_thr=' + g.thr] = { A: g.aHits, B: g.bFalse };
console.log('\n=== Q1 结论 ===');
console.log(best ? `最优: topK=${best.topK} scoreThreshold=${best.thr}（A=${best.aHits}/5, B=0）` : '⚠ 无 B-clean 组合');
const OUT = {
  facts: FACTS,
  queriesA: QUERIES_A, queriesB: QUERIES_B,
  grid: GRID, best,
  note: 'B 类零注入为硬门（R-COG-06 / 失败标准）；A 类 5/5 为 R-COG-02 目标，受 nomic-embed-text 中文语义上限约束',
};
const finalDir = mkdtempSync(path.join(tmpdir(), 'cog-final-'));
writeFileSync(finalDir + '/RESULT-golden-q1.json', JSON.stringify(OUT, null, 2));
// 机读结果行（cog-acceptance 稳态实跑判据）
// TSK-DEL-0481：无条件发射——原 `if (best)` 把「行存在性」耦合到功能成败上：
// B 类任一探针超时（200ms 硬顶下负荷常态）⇒ best=null ⇒ 整行消失 ⇒ 验收端记「未产出 RESULT」。
// 现在 best=null 也如实成行，由 cog-acceptance 记为合法 FAIL（判据/阈值/200ms 顶一律未动）。
{
  const to = GRID.reduce((n, g) => n + g.a.concat(g.b).filter((x) => x.skip === 'timeout').length, 0);
  emitResult({
    best: best ? { topK: best.topK, thr: best.thr, aHits: best.aHits, bFalse: best.bFalse, p95Tok: best.p95Tok } : null,
    rows: GRID.map((g) => ({
      topK: g.topK, thr: g.thr, aHits: g.aHits, bFalse: g.bFalse, p95Tok: g.p95Tok,
      ok: g.ok, unknown: g.unknown.length,
      timeouts: g.a.concat(g.b).filter((x) => x.skip === 'timeout').length,
      skipReasons: g.skipReasons.slice(0, 8),
    })),
    timeouts: to,
    grid: GRID.length,
    error: gridError || null,
  });
}
console.log('结果落盘: ' + finalDir + '/RESULT-golden-q1.json');
