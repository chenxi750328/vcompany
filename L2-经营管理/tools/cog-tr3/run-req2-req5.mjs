// ============================================================================
// COG 验收 · REQ-2（跨会话语义唤起）/ REQ-5（单会话长约束）真实执行 harness
//
// 为什么要有它（审计 R-L1）：
//   旧 cog-acceptance.py 的 REQ-2/REQ-5 判据 = 数 claims.jsonl 里谓词行数，
//   测的是「流程改进项」不是「认知层功能」。本 harness 用插件真实 pre-step 通道：
//     REQ-2：会话 A 写事实 → **会话 B** 查询 → 断言注入块命中 A 的 memoryId
//            （sourceSession 证据来自 store 行，不是自述）
//     REQ-5：会话 C 第 1 轮写约束 → 连续 11 轮后（step 12）查询 → 约束仍被注入
//
// 复算：node tools/cog-tr3/run-req2-req5.mjs
// 输出：reports/cog-req2-req5-<ts>/RESULT-req2-req5.json + 指纹由调用方计算
// ============================================================================
import { mkdtempSync, writeFileSync, readFileSync, readdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';

const PLUGIN = '/home/cx/dptest/plugins/cognition/index.js';
const OLLAMA = 'http://127.0.0.1:11434';
const mod = await import(PLUGIN);
const { putWithMerge, makeStore } = mod._internal;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function emb(text) {
  const r = await fetch(OLLAMA + '/api/embed', {
    method: 'POST',
    body: JSON.stringify({ model: 'bge-m3', input: [text] }),
  });
  if (!r.ok) throw new Error('embed http ' + r.status);
  const j = await r.json();
  return j.embeddings[0];
}

function freshScenario(tag, topK, thr) {
  const dir = mkdtempSync(path.join(tmpdir(), 'cog-req-' + tag + '-'));
  const cfg = {
    enabled: true,
    injectBudgetTokens: 4096,
    budgetProfile: 'baseline',
    topK, scoreThreshold: thr,
    embedEndpoint: OLLAMA,
    embedModel: 'bge-m3',
    // 测试钩子：默认 200ms 硬顶（契约不变）；仅用于确定性验证「超顶重试」分支
    retrieveTimeoutMs: Number(process.env.COG_REQ5_TIMEOUT_MS || 200),
    evictionPolicy: { highWater: 64, lowWater: 48, quoteBoost: 0.3, boostHalfLifeH: 6 },
    storePath: dir + '/store.jsonl',
    tracePath: dir + '/logs/cognition',
  };
  writeFileSync(dir + '/cfg.json', JSON.stringify(cfg, null, 2));
  return { dir, cfg };
}

let HOOKS = null;
function attach(dir) {
  process.env.COG_CONFIG = dir + '/cfg.json';
  const hooks = {};
  mod.apply({
    logger: () => ({ info: () => {}, warn: () => {}, error: () => {} }),
    on: (ev, h) => (hooks[ev] = h),
  });
  HOOKS = hooks;
  return hooks;
}

// 单步：真实 pre-step 通道（与宿主 0.2 同形）
async function step(sessionId, text, stepNo = 1) {
  const dec = {
    kind: 'enter',
    messages: [{ id: 'u-' + sessionId + '-' + stepNo, role: 'user', source: { kind: 'user' }, content: [{ type: 'text', text }] }],
  };
  const payload = { agent: { session: { id: sessionId }, identity: { id: 'chenxiaojiu' } }, step: stepNo };
  const out = await HOOKS['agent/pre-step'](payload, async () => dec);
  const inj = (out.messages || []).find((m) => m && m.source && m.source.kind === 'plugin:cognition');
  return { injected: !!inj, injText: inj ? JSON.stringify(inj.content) : '', out };
}

function readTrace(dir) {
  const events = [];
  try {
    const f = readdirSync(dir + '/logs/cognition').filter((x) => x.endsWith('.jsonl'));
    for (const x of f) {
      for (const l of readFileSync(dir + '/logs/cognition/' + x, 'utf8').split('\n').filter(Boolean)) {
        try { events.push(JSON.parse(l)); } catch {}
      }
    }
  } catch {}
  return events;
}

function storeRows(dir) {
  try {
    return readFileSync(dir + '/store.jsonl', 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l));
  } catch { return []; }
}

// ── REQ-2：跨会话语义唤起 ─────────────────────────────────────────────────
async function runReq2() {
  const { dir, cfg } = freshScenario('req2', 4, 0.65);
  attach(dir);
  // 会话 A：写入事实（自动抽取 → store 行 sessionId=sess-A）
  await step('sess-A', '记住这条 COG 黄金事实：评审工作台服务监听端口是 8300。', 1);
  await sleep(400);
  const rowsAfterA = storeRows(dir);
  // 会话 B：查询同一事实 → 期望注入 A 的行
  const rB = await step('sess-B', '评审工作台挂在哪个端口上？', 1);
  const traceB = readTrace(dir).filter((e) => e.event === 'inject' && e.sourceSession === 'sess-B');
  const injectedIds = traceB.length ? traceB[traceB.length - 1].hits : [];
  const sourceSessions = rowsAfterA.filter((r) => injectedIds.includes(r.eventId)).map((r) => r.sessionId);
  const crossSession = sourceSessions.includes('sess-A') && injectedIds.length > 0;
  return {
    case: 'REQ-2 跨会话语义唤起',
    result: crossSession && rB.injected ? 'PASS' : 'FAIL',
    evidence: {
      writeRows: rowsAfterA.length,
      sessionB_injected: rB.injected,
      injectedHits: injectedIds.length,
      sourceSessions,
      cross_session_hit: crossSession,
    },
    dir,
  };
}

// ── REQ-5：单会话长约束（>10 轮）──────────────────────────────────────────
// 判据 v1.1（测试席陈正齐主笔，VP 2026-10-28 裁 A）：测量单元=第 13 步；仅当该步
// `skip(reason=timeout)` 且无同级 inject 才允许重试；总尝试 ≤4（首查 1 + 至多重试 3）；
// 重试间隔固定 150ms；不动 200ms 硬顶/0.65 阈值/topK=4/11 轮口径（A 方案不动产品侧）。
// 判定三值化：命中→PASS；全有 inject 但无命中→FAIL(constraint_missing)；
// 全无 inject 且至少一次 timeout→FAIL(transport_unresolved，**不得表述为约束丢失**)。
function cosine(a, b) {
  let num = 0, da = 0, db = 0;
  for (let i = 0; i < a.length; i++) { num += a[i] * b[i]; da += a[i] * a[i]; db += b[i] * b[i]; }
  return num / (Math.sqrt(da) * Math.sqrt(db) || 1);
}

async function runReq5() {
  const { dir, cfg } = freshScenario('req5', 4, 0.65);
  attach(dir);
  const CONSTRAINT = '记住约束：部署前必须跑 plugin-gate 门禁，禁止跳过。';
  await step('sess-C', CONSTRAINT, 1);
  await sleep(300);
  const filler = [
    '今天下午的评审会几点开始？',
    '事务看板一共有多少条？',
    '状态看板显示哪些项目？',
    '资源看板有几个席位？',
    '最近一次审计是什么时候？',
    'gate-live 和 gates.py 为什么会对不上？',
    'C13 设计文档里 basline 怎么分层？',
    'RR-05 的签字三步是哪三步？',
    'QW27B 并发上限是多少？',
    'DSH 3081 端口归哪个服务？',
    '基线文件 sha256 怎么防篡改？',
  ];
  for (let i = 0; i < filler.length; i++) {
    await step('sess-C', filler[i], i + 2);
    await sleep(80);
  }

  const QUERY = '部署前必须跑什么门禁？';
  const QUERY_STEP = filler.length + 2;
  const MAX_ATTEMPTS = 4;        // B1：首查 1 + 至多重试 3（与报告 §5「重试至多 3 次」一致）
  const RETRY_DELAY_MS = 150;    // B3 写死
  const qvec = await emb(QUERY); // 仅用于 hits[].score 复算，不改变检索行为

  const attemptsDetail = [];
  let timeoutSkips = 0;
  let hitAttempt = 0;
  let sawInject = false;
  let sawTimeout = false;
  let lastHits = [];

  for (let a = 1; a <= MAX_ATTEMPTS; a++) {
    const before = readTrace(dir).length;
    const t0 = Date.now();
    const r = await step('sess-C', QUERY, QUERY_STEP);
    const elapsed = Date.now() - t0;
    const evs = readTrace(dir).slice(before);
    const inj = evs.filter((e) => e.event === 'inject' && e.sourceSession === 'sess-C');
    // 注意：插件的 timeout skip 事件不带 sourceSession（只有 reason/queryLen），故不按会话过滤
    const skips = evs.filter((e) => e.event === 'skip');
    const timeoutEv = skips.find((e) => String(e.reason) === 'timeout');
    const rows = storeRows(dir);
    const constraintRows = rows.filter((x) => x.text && x.text.indexOf('部署前必须跑 plugin-gate') !== -1);
    const constraintIds = new Set(constraintRows.map((x) => x.eventId));

    const det = {
      attempt: a,
      step: QUERY_STEP,
      elapsed_ms: elapsed,
      finish: inj.length ? 'inject' : (skips.length ? 'skip' : 'no_event'),
      reason: inj.length ? null : (timeoutEv ? 'timeout' : (skips[0] ? String(skips[0].reason) : null)),
      inject: inj.length > 0,
      hits: [],
    };

    if (inj.length) {
      sawInject = true;
      const last = inj[inj.length - 1];
      lastHits = last.hits || [];
      det.hits = lastHits.map((id) => {
        const row = rows.find((x) => x.eventId === id);
        const sc = row && Array.isArray(row.vec) ? cosine(qvec, row.vec) : null;
        return { eventId: id, score: sc === null ? null : Number(sc.toFixed(4)) };
      });
      if (lastHits.some((id) => constraintIds.has(id))) hitAttempt = a;
      attemptsDetail.push(det);
      break;                                   // 有 inject 即判定（v1.1 §5：仅 timeout+无 inject 才重试）
    }

    if (timeoutEv) { sawTimeout = true; timeoutSkips++; }
    attemptsDetail.push(det);
    if (timeoutEv && a < MAX_ATTEMPTS) { await sleep(RETRY_DELAY_MS); continue; }
    break;
  }

  const rowsEnd = storeRows(dir);
  const constraintRowsEnd = rowsEnd.filter((x) => x.text && x.text.indexOf('部署前必须跑 plugin-gate') !== -1);
  const evictCount = readTrace(dir).filter((e) => e.event === 'evict').length;
  const result = hitAttempt > 0 ? 'PASS' : 'FAIL';
  const reason = hitAttempt > 0
    ? ''
    : (!sawInject && sawTimeout ? 'transport_unresolved' : 'constraint_missing');

  return {
    case: 'REQ-5 单会话长约束（>10 轮）',
    result,
    evidence: {
      case: 'REQ-5',
      result,
      reason,
      rounds: QUERY_STEP,
      filler_rounds: filler.length,
      constraint_eventId: constraintRowsEnd.length ? constraintRowsEnd[0].eventId : null,
      query: QUERY,
      attempts: attemptsDetail.length,
      max_attempts: MAX_ATTEMPTS,
      timeout_skips: timeoutSkips,
      hit_attempt: hitAttempt || null,
      attempts_detail: attemptsDetail,
      config_snapshot: {
        retrieveTimeoutMs: cfg.retrieveTimeoutMs,
        scoreThreshold: cfg.scoreThreshold,
        topK: cfg.topK,
        store_rows: rowsEnd.length,
        highWater: (cfg.evictionPolicy || {}).highWater,
        evict: evictCount,
      },
      ts: new Date().toISOString(),
      // ── 旧字段保留（不得回归）──
      constraint_written: constraintRowsEnd.length > 0,
      final_injected: sawInject,
      hits: lastHits.length,
      constraint_hit_after_11_rounds: hitAttempt > 0,
      degraded_all_attempts: !sawInject && sawTimeout,
    },
    dir,
  };
}

// ── 主执行 ────────────────────────────────────────────────────────────────
const t0 = Date.now();
const req2 = await runReq2();
const req5 = await runReq5();
const out = {
  harness: 'tools/cog-tr3/run-req2-req5.mjs',
  ts: new Date().toISOString(),
  params: { embedModel: 'bge-m3', topK: 4, scoreThreshold: 0.65, retrieveTimeoutMs: 200 },
  cases: [req2, req5],
  fail: [req2, req5].filter((c) => c.result !== 'PASS').length,
  elapsedMs: Date.now() - t0,
};
console.log('\n=== REQ-2 / REQ-5 真实执行 ===');
for (const c of out.cases) console.log(`  ${c.case}: ${c.result} | ${JSON.stringify(c.evidence)}`);
console.log(`结果: PASS ${out.cases.length - out.fail} | FAIL ${out.fail}`);
console.log('RESULT:' + JSON.stringify(out));
