// ============================================================================
// COG 评审批注 #10/#11 机械验收 harness —— 直驱真实 apply()，零 LLM、零云端
// 嵌入后端 = 本地确定性 mock（由 model-label-test.py 起，端口 11780）
// 用法: node model-label-harness.mjs <scenario> <cfgPath> <extraJsonPath>
// scenario: write | recall | mergeguard
// ============================================================================
import { readFileSync } from 'node:fs';

const PLUGIN = '/home/cx/dptest/plugins/cognition/index.js';
const mod = await import(PLUGIN);

const scenario = process.argv[2];
const cfgPath = process.argv[3];
const extra = process.argv[4] ? JSON.parse(readFileSync(process.argv[4], 'utf8')) : {};
process.env.COG_CONFIG = cfgPath;

function attach() {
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

async function step(hooks, sessionId, n, query) {
  const messages = [
    { id: 'u-' + sessionId + '-' + n, role: 'user', content: [{ type: 'text', text: query }] },
  ];
  const dec = { kind: 'enter', messages };
  const payload = { agent: { session: { id: sessionId }, identity: { id: 'chenxiaojiu' } }, step: n };
  if (!hooks['agent/pre-step']) throw new Error('no agent/pre-step hook');
  return hooks['agent/pre-step'](payload, async () => dec);
}

const out = { scenario, cfgPath };

if (scenario === 'write' || scenario === 'recall') {
  const { hooks, logs } = attach();
  const dec = await step(hooks, scenario === 'write' ? 'sess-write' : 'sess-read', 1, extra.query);
  out.msgCount = (dec && dec.messages ? dec.messages.length : 0);
  out.injected = !!(dec && dec.messages && dec.messages.some((m) => m.source && String(m.source.kind).startsWith('plugin:cognition')));
  out.lastMsgText = dec && dec.messages && dec.messages.length
    ? String(dec.messages[dec.messages.length - 1].content.map((c) => c.text || '').join('')).slice(0, 200)
    : '';
  out.logs = logs;
} else if (scenario === 'mergeguard') {
  const cfg = JSON.parse(readFileSync(cfgPath, 'utf8'));
  const store = mod._internal.makeStore(cfg, () => {});
  const trace = () => {};
  const meta = (vec, model) => ({
    sessionId: 's-' + model, stepId: '1', agentId: 'chenxiaojiu',
    vec, embedModel: model, embedDim: vec.length,
  });
  const cand = (text, hash) => ({ text, hash, importance: 0.5, locked: false });
  // r0：无标签「存量」行（TR2 之前写入的形态）
  const r0 = mod._internal.putWithMerge(store, cand('红线：嵌入服务必须监听 127.0.0.1:11780。', 'h-legacy'),
    { sessionId: 's-legacy', stepId: '1', agentId: 'chenxiaojiu', vec: extra.vecA }, cfg, () => {}, trace);
  out.activeAfterR0 = store.active().length;
  // r1：同向量但带标签 → 不可比（旧行无标签）→ 不得 stale
  const r1 = mod._internal.putWithMerge(store, cand('红线：嵌入服务必须监听 127.0.0.1:11780 端口。', 'h-unl-guard'),
    meta(extra.vecA, 'mockA'), cfg, () => {}, trace);
  out.activeAfterR1 = store.active().length;
  // r2：跨模型（mockA2）向量数值完全相同 → 不得 stale mockA 行
  const r2 = mod._internal.putWithMerge(store, cand('红线：嵌入服务必须监听 127.0.0.1:11780 之上。', 'h-cross-b'), meta(extra.vecB, 'mockA2'), cfg, () => {}, trace);
  out.activeAfterR2 = store.active().map((r) => ({ eventId: r.eventId, embedModel: r.embedModel, embedDim: r.embedDim, state: r.state }));
  // r3：同模型（mockA2）向量相同 → 新者胜，应 stale r2
  const r3 = mod._internal.putWithMerge(store, cand('红线：嵌入服务必须监听 127.0.0.1:11780 之上之上。', 'h-same-c'), meta(extra.vecC, 'mockA2'), cfg, () => {}, trace);
  out.r0 = r0; out.r1 = r1; out.r2 = r2; out.r3 = r3;
  out.cosCross = mod._internal.cosine(extra.vecA, extra.vecB);
  out.cosSame = mod._internal.cosine(extra.vecB, extra.vecC);
  out.activeFinal = store.active().map((r) => ({ eventId: r.eventId, embedModel: r.embedModel, embedDim: r.embedDim, state: r.state }));
  out.allRows = [...store.recs.values()].map((r) => ({ eventId: r.eventId, embedModel: r.embedModel, embedDim: r.embedDim, state: r.state }));
}

console.log(JSON.stringify(out));
