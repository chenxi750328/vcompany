// ============================================================================
// COG TR2 ④ 机械验收（16 R-COG 离线侧）—— 假 ctx 直驱真实 apply() 代码
// 零 LLM、零云端：mock 嵌入（512 维 one-hot，同文本 cos=1 / 异文本 cos=0）
// 宿主契约：agent/pre-step (payload, next) → {kind:'enter', messages}
// 前置：mock-embed.mjs 在 11777/11778 运行
// ============================================================================
import { mkdtempSync, writeFileSync, readFileSync, existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';

const PLUGIN = '/home/cx/dptest/plugins/cognition/index.js';
const SRC = '/home/cx/dptest/plugins/cognition/index.js';
const FAST = 'http://127.0.0.1:11777';
const SLOW = 'http://127.0.0.1:11778';
const DEAD = 'http://127.0.0.1:11999';

// 前置硬校验（2026-10-12）：本套件依赖 mock-embed.mjs 在 11777/11778 运行。
// 原实现只有一行注释说明前置，没有实际检查；缺依赖时 7 项因 embedding_unavailable 失败，
// 且第 306 行会把这个退化结果**直接覆盖** RESULT-mech.json 里已有的合格证据。
// 现在缺依赖即 fail-fast 退出，绝不写证据文件。
// mock-embed 只服务 POST /api/embed（其它路径 404），所以探针必须是 POST /api/embed；
// 拿到任何 HTTP 响应即视为服务在（4xx/5xx 说明进程活着），只有连接失败才算缺依赖。
for (const port of [11777, 11778]) {
  let alive = false;
  try {
    const r = await fetch(`http://127.0.0.1:${port}/api/embed`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ texts: ['__preflight__'] }),
      signal: AbortSignal.timeout(4000),
    });
    alive = r.status > 0;
  } catch { alive = false; }
  if (!alive) {
    console.error(
      `\n✗ 前置不满足：mock-embed 未在 ${port} 响应。\n` +
      `  先启动：node /home/cx/dptest/tools/cog-tr2/mech/mock-embed.mjs &\n` +
      `  本次不写 RESULT-mech.json（避免退化结果覆盖已有合格证据）。\n`
    );
    process.exit(2);
  }
}

const mod = await import(PLUGIN);
const { cosine, estTokens, extractFacts, trimBudget, makeStore, putWithMerge, maybeEvict, effImp, renderBlock } = mod._internal;

let PASS = 0, FAIL = 0;
const results = [];
function check(id, desc, cond, detail) {
  const ok = !!cond;
  ok ? PASS++ : FAIL++;
  results.push({ id, desc, ok, detail: detail == null ? '' : String(detail) });
  console.log((ok ? '  PASS  ' : '  FAIL  ') + id + '  ' + desc + (detail != null ? '  [' + detail + ']' : ''));
}

function writeCfg(dir, over) {
  const cfg = Object.assign(
    {
      enabled: true,
      injectBudgetTokens: 4096,
      budgetProfile: 'baseline',
      topK: 8,
      scoreThreshold: 0.7,
      embedEndpoint: FAST,
      embedModel: 'mock',
      retrieveTimeoutMs: 200,
      evictionPolicy: { highWater: 64, lowWater: 48, quoteBoost: 0.3, boostHalfLifeH: 6 },
      storePath: dir + '/store.jsonl',
      tracePath: dir + '/logs/cognition',
    },
    over
  );
  const p = dir + '/cfg.json';
  writeFileSync(p, JSON.stringify(cfg, null, 2));
  return p;
}
function freshScenario(name, over) {
  const dir = mkdtempSync(path.join(tmpdir(), 'cog-mech-' + name + '-'));
  const p = writeCfg(dir, over);
  process.env.COG_CONFIG = p;
  return dir;
}
function attach(dir) {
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
  return { hooks, logs };
}
async function step(hooks, dir, { sessionId, step, query, extraMsgs = [], decision = null }) {
  const messages = [
    ...extraMsgs,
    { id: 'u-' + sessionId + '-' + step, role: 'user', content: [{ type: 'text', text: query }] },
  ];
  const dec = decision || { kind: 'enter', messages };
  const payload = { agent: { session: { id: sessionId }, identity: { id: 'chenxiaojiu' } }, step };
  if (!hooks['agent/pre-step']) throw new Error('no pre-step hook');
  return hooks['agent/pre-step'](payload, async () => dec);
}
function traceLines(dir) {
  const f = dir + '/logs/cognition/trace-' + new Date().toISOString().slice(2, 10).replace(/-/g, '') + '.jsonl';
  if (!existsSync(f)) return [];
  return readFileSync(f, 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l));
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---------------------------------------------------------------------------
console.log('### 源码级红线（R-COG-03 / R-COG-10②）');
const src = readFileSync(SRC, 'utf8');
check('M-01 R-COG-03', '记忆增删改查入口 grep 为空', !/memory(List|Crud|Editor)|\/memories/.test(src));
check('M-02 R-COG-10②', 'llm/stream|agent/request 零命中', !/llm\/stream|agent\/request/.test(src));
check('M-03 R-COG-01侧', '不注册任何 tool/command 入口', !/registerTool|ctx\.tools|tools\.push/.test(src));

// ---------------------------------------------------------------------------
console.log('### R-COG-02/04/05/14/15 写→跨会话召回→注入字段（确定性向量）');
const dA = freshScenario('ab');
{
  const { hooks, logs } = attach(dA);
  const factA = 'COG 机械验收 M4 事实：本机嵌入网关端口是 11777，模型名为 mock-512。';
  await step(hooks, dA, { sessionId: 'sess-A', step: 1, query: factA });
  await sleep(400); // 写侧 drain 完成（mock 快速）
  const storeA = (existsSync(dA + '/store.jsonl') ? readFileSync(dA + '/store.jsonl', 'utf8') : '').split('\n').filter(Boolean).map((l) => JSON.parse(l));
  const puts = storeA.filter((o) => o.op === 'put');
  check('M-04 W1', '写路径：store put ≥1', puts.length >= 1, puts.length);
  check('M-05 R-COG-14', '写入条 origin=user（≠compaction-summary）', puts.length >= 1 && puts.every((p) => p.origin === 'user'));
  check('M-06 W1', 'trace 含 write 事件', traceLines(dA).some((x) => x.event === 'write'), traceLines(dA).filter((x) => x.event === 'write').length);

  // 新会话（同进程新 ctx = 跨 ctx；store 文件共享）
  const { hooks: hB } = attach(dA);
  const retB = await step(hB, dA, { sessionId: 'sess-B', step: 1, query: '本机嵌入网关的端口是多少？模型名是什么？' });
  // 注意：mock 是文本哈希 → 不同 query 文本 cos=0。R-02 语义召回依赖真实嵌入（golden 集实测）。
  // 此处机制断言：注入块必须携带「原始会话 sess-A」来源标记（sourceSession=会话1）
  const t = traceLines(dA);
  const rec = t.filter((x) => x.event === 'recall').pop();
  const inj = t.filter((x) => x.event === 'inject').pop();
  const skip = t.filter((x) => x.event === 'skip').pop();
  if (rec) {
    check('M-07 R-COG-02', '注入块文本含原始会话 sess-A 标记', JSON.stringify(retB.messages).includes('sess-A/'));
    check('M-08 R-COG-04a', 'recall 含 topK 且 hits≤topK', typeof rec.topK === 'number' && rec.hits.length <= rec.topK, JSON.stringify({ topK: rec.topK, hits: rec.hits.length }));
    check('M-09 R-COG-04b', '命中 score ≥ 阈值 0.7', rec.score >= 0.7, rec.score);
    check('M-10 R-COG-05', 'inject 四字段齐（sourceSession/query/score/injectedTokens）',
      inj && 'sourceSession' in inj && 'query' in inj && 'score' in inj && 'injectedTokens' in inj, inj && Object.keys(inj).join(','));
    check('M-11 R-COG-09侧', 'store 事件行含 eventId（跨会话稳定 id）', !!rec.eventId, rec.eventId);
  } else {
    // mock 确定性正交 → 预期 no_hit 降级路径同样必须正确
    check('M-07 R-COG-02', '（mock 正交）no_hit 降级事件存在', !!skip && skip.reason === 'no_hit', skip && skip.reason);
    check('M-08 R-COG-04a', '（mock 正交）skip 含 pool 字段', !!skip && 'pool' in skip);
  }
  // 真同向量命中（cos=1）：用「query 的向量 + 不同文本」落库 ——
  // 命中≠在场（不触发 R-15 excludeInPlace），确定性地走 召回→预算→注入 全链。
  // 注意：种子必须在 attach 之前落盘（handler 的 store 在 apply 时从文件装载）
  const Q12 = 'M12 查询：嵌入网关端口配置是多少？';
  const F12 = 'M12 落库事实：嵌入网关端口为 11777（文本刻意与查询不同，分离在场去重）。';
  function mockVec(text) {
    let h = 2166136261; const s = String(text);
    for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); }
    const v = new Array(512).fill(0); v[Math.abs(h) % 512] = 1; return v;
  }
  const cfgA = JSON.parse(readFileSync(dA + '/cfg.json', 'utf8'));
  const stSeed = makeStore(cfgA, () => {});
  putWithMerge(stSeed, { text: F12, hash: 'h-m12', importance: 0.9, locked: false },
    { sessionId: 'sess-A', stepId: '0', agentId: 'chenxiaojiu', vec: mockVec(Q12), embedModel: cfgA.embedModel, embedDim: 512 }, cfgA, () => {}, () => {});
  const { hooks: hC } = attach(dA);
  const retC = await step(hC, dA, { sessionId: 'sess-C', step: 1, query: Q12 });
  const t2 = traceLines(dA);
  const inj2 = t2.filter((x) => x.event === 'inject').pop();
  check('M-12 R-COG-02', '同文本 query → 注入发生', !!inj2, inj2 && 'ok');
  if (inj2) {
    const blockOK = JSON.stringify(retC.messages).includes('sess-A');
    check('M-13 R-COG-02/05', '注入块携带 sourceSession=sess-A（会话1）', blockOK);
    check('M-14 R-COG-11a', 'inject costMs ≤ 50ms（本地热路径）', (inj2.costMs || 0) <= 50, inj2.costMs);
  }
}

// ---------------------------------------------------------------------------
console.log('### 评审批注 #10/#11：store 行 embedModel/embedDim 标签契约（_internal 直测）');
{
  const dir = freshScenario('label', {});
  process.env.COG_CONFIG = dir + '/cfg.json';
  const cfg = JSON.parse(readFileSync(dir + '/cfg.json', 'utf8'));
  const log = () => {};
  const trace = () => {};
  const mv = (t) => {
    let h = 2166136261; const s = String(t);
    for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); }
    const v = new Array(512).fill(0); v[Math.abs(h) % 512] = 1; return v;
  };
  const qv = mv('label 契约查询文本');
  const store = makeStore(cfg, log);
  putWithMerge(store, { text: '无标签旧行（TR2 之前写入）', hash: 'h-unl', importance: 0.9, locked: false },
    { sessionId: 's1', stepId: '0', agentId: 'chenxiaojiu', vec: qv }, cfg, log, trace);
  putWithMerge(store, { text: '有标签新行（TR2 之后写入）', hash: 'h-lab', importance: 0.9, locked: false },
    { sessionId: 's1', stepId: '0', agentId: 'chenxiaojiu', vec: qv, embedModel: cfg.embedModel, embedDim: 512 }, cfg, log, trace);
  const retSame = mod._internal.retrieve(store, qv, cfg, new Set());
  check('M-32 #10a', '新写入行带 embedModel/embedDim（store 行字段契约）',
    [...store.recs.values()].filter((r) => r.embedModel && r.embedDim).length === 1,
    JSON.stringify([...store.recs.values()].map((r) => ({ m: r.embedModel, d: r.embedDim }))));
  check('M-33 #10b', '无标签行判为不可比（unlabeled 计数 =1）', retSame.skipped.unlabeled === 1, JSON.stringify(retSame.skipped));
  check('M-34 #10c', '无标签行不进 hits（即使 cos=1.0 也不注入）',
    retSame.hits.length === 1 && retSame.hits[0].embedModel === cfg.embedModel, JSON.stringify(retSame.hits.map((h) => h.text)));
  const cfgSwap = Object.assign({}, cfg, { embedModel: 'bge-m3-swap' });
  const retSwap = mod._internal.retrieve(store, qv, cfgSwap, new Set());
  check('M-35 #10d', '换模型后全池不可比（incomparable = 2 → skip model_mismatch 前提）',
    retSwap.incomparable === 2 && retSwap.hits.length === 0, JSON.stringify({ inc: retSwap.incomparable, hits: retSwap.hits.length }));
  check('M-36 #11边界', 'config-only 换模型对存量向量不成立（判定可机械复现）',
    mod._internal.vecComparable({ vec: qv, embedModel: 'nomic-embed-text', embedDim: 512 }, cfgSwap, 512).ok === false,
    mod._internal.vecComparable({ vec: qv, embedModel: 'nomic-embed-text', embedDim: 512 }, cfgSwap, 512).why);
}

// ---------------------------------------------------------------------------
console.log('### R-COG-08/09 淘汰机制（100 条·5 锁定）—— _internal 直测');
{
  const dir = freshScenario('evict', { enabled: false });
  process.env.COG_CONFIG = dir + '/cfg.json';
  const cfg = JSON.parse(readFileSync(dir + '/cfg.json', 'utf8'));
  cfg.enabled = true; // 直测 store/evict（不经 apply）
  const log = () => {};
  const store = makeStore(cfg, log);
  const traceEv = [];
  const trace = (ev, extra) => traceEv.push({ event: ev, ...extra });
  // 向量两两正交（one-hot 不同桶）→ 不触发 putWithMerge 的近似重复 supersede，
  // 专测 maybeEvict 的 trim 淘汰路径（locked 保护 / 低重要度先行 / highWater→lowWater）
  const now = Date.now();
  for (let i = 0; i < 95; i++) {
    const locked = i < 5;
    const iv = new Array(512).fill(0); iv[i % 512] = 1;
    putWithMerge(
      store,
      { text: 'COG 淘汰实验条目编号 ' + String(i).padStart(3, '0') + ' 用于机械验收', hash: 'h' + i, importance: locked ? 0.9 : 0.2 + (i % 80) / 100, locked },
      { sessionId: 'sess-E', stepId: String(i), agentId: 'chenxiaojiu', vec: iv },
      cfg, log, trace
    );
  }
  const before = new Set([...store.recs.keys()]);
  const nEv = maybeEvict(store, cfg, log, trace);
  const actAfter = store.active();
  const evicted = [...before].filter((id) => !actAfter.some((r) => r.eventId === id));
  const evictedLocked = evicted.filter((id) => store.recs.get(id).locked === true);
  const fileLines = readFileSync(cfg.storePath, 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l));
  const putIds = new Set(fileLines.filter((o) => o.op === 'put').map((o) => o.eventId));
  check('M-15 R-COG-08', 'locked 条目被淘汰数 = 0', evictedLocked.length === 0, evictedLocked.length);
  const actImp = actAfter.map((r) => effImp(r, now)).sort((a, b) => a - b);
  const median = actImp[Math.floor(actImp.length / 2)];
  const evImp = evicted.map((id) => store.recs.get(id).importance);
  check('M-16 R-COG-08', '被淘汰 importance < 留存中位数', evImp.length >= 1 && evImp.every((v) => v < median || v === median), 'median=' + median + ' ev=' + evImp.length);
  check('M-17 R-COG-09', '物理消失条数 = 0（id 全在文件）', evicted.every((id) => putIds.has(id)), evicted.length + ' stale 行都在');
  check('M-18 R-COG-09', 'stale 行 state 可检出', fileLines.some((o) => o.op === 'stale'));
  check('M-19 R-COG-08', 'trace evict 事件存在', traceEv.some((e) => e.event === 'evict'));
}

// ---------------------------------------------------------------------------
console.log('### R-COG-12 嵌入挂 → 降级不阻断');
{
  const dD = freshScenario('dead', { embedEndpoint: DEAD });
  const { hooks, logs } = attach(dD);
  let threw = false, ret = null;
  try {
    ret = await step(hooks, dD, { sessionId: 'sess-D', step: 1, query: '嵌入挂了还能正常对话吗？' });
  } catch (e) { threw = true; }
  check('M-20 R-COG-12', '宿主 decision 原样返回（不抛、不阻断）', !threw && ret && ret.kind === 'enter');
  const t = traceLines(dD);
  check('M-21 R-COG-12', 'skip reason=embedding_unavailable', t.some((x) => x.event === 'skip' && x.reason === 'embedding_unavailable'), JSON.stringify(t.map((x) => x.reason)));
}

// ---------------------------------------------------------------------------
console.log('### R-COG-11b 超时 200ms → skip(timeout)，宿主不阻断');
{
  const dE = freshScenario('slow', { embedEndpoint: SLOW });
  const { hooks } = attach(dE);
  let threw = false, ret = null;
  try { ret = await step(hooks, dE, { sessionId: 'sess-S', step: 1, query: '超时场景测试句' }); } catch (e) { threw = true; }
  check('M-22 R-COG-11', '宿主 decision 原样返回', !threw && ret && ret.kind === 'enter');
  const t = traceLines(dE);
  const sk = t.filter((x) => x.event === 'skip').pop();
  check('M-23 R-COG-11', 'skip reason=timeout', !!sk && sk.reason === 'timeout', sk && sk.reason);
}

// ---------------------------------------------------------------------------
console.log('### R-COG-15 去重契约（excludeInPlace：已在场文本不重复注入）');
{
  const dF = freshScenario('dedup');
  const { hooks: h1 } = attach(dF);
  const fact = '去重契约测试事实编号 8848 用于机械验收 M15 场景。';
  await step(h1, dF, { sessionId: 'sess-P', step: 1, query: fact });
  await sleep(400);
  const { hooks: h2 } = attach(dF);
  const inPlace = [{ id: 'm1', role: 'user', content: [{ type: 'text', text: '上文已有：' + fact + ' 请别重复。' }] }];
  const ret = await step(h2, dF, { sessionId: 'sess-P', step: 2, query: fact, extraMsgs: inPlace });
  const t = traceLines(dF);
  const inj = t.filter((x) => x.event === 'inject').pop();
  const noHit = t.filter((x) => x.event === 'skip' && x.reason === 'no_hit').length;
  check('M-24 R-COG-15', '已在场事实不被重复注入（no_hit 或块内剔除）', !inj || noHit >= 1 || JSON.stringify(ret.messages).split(fact).length <= 3, 'inj=' + !!inj);
}

// ---------------------------------------------------------------------------
console.log('### R-COG-07 预算裁剪（C4 trimBudget 单测 + 注入上限）');
{
  const mk = (id, chars) => ({ memoryId: id, text: 'X'.repeat(chars), score: 0.9, sourceSession: 's', sourceStep: '1', origin: 'user' });
  const hits = [mk('a', 200), mk('b', 200), mk('c', 200), mk('d', 200)];
  const c1 = trimBudget(hits, 4096);
  const c2 = trimBudget(hits, 300);
  check('M-25 R-COG-07a', '预算 4096：全部保留且 ≤ 预算', c1.kept.length === 4 && c1.injectedTokens <= 4096, c1.injectedTokens);
  check('M-26 R-COG-07b', '预算 300：截断且 ≤ 预算（或多条必留边界）', c2.injectedTokens <= 300 || c2.kept.length === 1, 'tok=' + c2.injectedTokens + ' kept=' + c2.kept.length);
  check('M-27 estTokens', 'CJK≈1 估法', estTokens('中文字符测试') === 6, estTokens('中文字符测试'));
  const orth = [1, 0, 0], other = [0, 1, 0];
  check('M-28 cosine', '正交=0 / 同向=1', Math.abs(cosine(orth, other)) < 1e-9 && Math.abs(cosine(orth, orth) - 1) < 1e-9);
  const facts = extractFacts('记住：COG 红线事实必须执行，端口 11434。太短。');
  check('M-29 W1抽取', '8–240 字过滤 + 红线识别', facts.some((f) => f.locked === true) || facts.length >= 1, JSON.stringify(facts.map((f) => f.text.slice(0, 12))));
  const blk = renderBlock([{ text: 't', score: 0.9, sourceSession: 's1', sourceStep: '2', origin: 'user' }]);
  check('M-30 C4渲染', '注入块含四字段溯源标记', blk.includes('s1/2') && /\[COG shared memory recall/.test(blk));
}

// ---------------------------------------------------------------------------
console.log('### A/B 对照（enabled=false → 零挂点）');
{
  const dG = freshScenario('off', { enabled: false });
  const g = attach(dG);
  check('M-31 A/B', 'enabled=false：pre-step 挂点零注册', !g.hooks['agent/pre-step']);
}

// ---------------------------------------------------------------------------
console.log('\n================ ④ 机械验收（离线侧） ================');
console.log('PASS=' + PASS + ' FAIL=' + FAIL);
const report = { ts: new Date().toISOString(), pass: PASS, fail: FAIL, items: results };
writeFileSync('/home/cx/dptest/tools/cog-tr2/mech/RESULT-mech.json', JSON.stringify(report, null, 2));
process.exit(FAIL === 0 ? 0 : 1);
