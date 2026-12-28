// lr-e2e-replay.mjs —— 用被测插件自身的导出函数复放测试实例会话日志
// 用法: node tools/lr-e2e-replay.mjs <session.v4.jsonl.zstd 路径>
// 回答一个问题:给定这些事件,judge 判不判循环?(隔离「判定逻辑」与「事件投递」两段)
import { execSync } from 'node:child_process';
import { metricsFromEvents, judgeWindow, judgeTurn, judgeBody } from '/home/cx/.dsh-02-lrtest/profiles/web/plugins/loop-recovery.js';

const file = process.argv[2];
if (!file) { console.error('usage: node lr-e2e-replay.mjs <session.v4.jsonl.zstd>'); process.exit(2); }
const raw = execSync(`zstd -dc ${JSON.stringify(file)}`, { maxBuffer: 1 << 28 }).toString();

// 与测试档 cordis.patch.yml 完全一致的配置
const cfg = {
  enabled: true, dryRun: false,
  repeatTimes: 3, repeatSpanMinutes: 0.4,
  minNonEmpty: 6, dominantMin: 4, sameActionTimes: 4,
  matureSeconds: 30, windowTurns: 6, windowCallsMin: 4, windowSameActionMin: 4,
  bodyRepeatTurns: 3, bodyRepeatMinLen: 120,
  denyToolsMinutes: 1, maxRecoveriesPer10min: 3,
};

const events = [];
for (const line of raw.split('\n')) {
  if (!line.trim()) continue;
  try { events.push(JSON.parse(line)); } catch { /* skip */ }
}

// 模拟插件的 evaluate 时序:每收到一条 tool/result、assistant/message、turn/end 就评估一次
const buf = [];
const completed = new Set();
const judged = new Set();
let currentTurn = null;

function evaluate(point) {
  const per = metricsFromEvents(buf);
  const turns = [...per.keys()].sort((a, b) => a - b);
  const doneTurns = turns.filter((t) => completed.has(t));
  // W1
  if (doneTurns.length) {
    const convicted = doneTurns[doneTurns.length - 1];
    const key = `w1:${convicted}`;
    if (!judged.has(key)) {
      const w = judgeWindow(per, doneTurns, cfg);
      if (w.loop) { judged.add(key); console.log(`[${point}] ★ W1 定罪 turn=${convicted}`, JSON.stringify(w.detail)); return; }
    }
    const bkey = `s6:${convicted}`;
    if (!judged.has(bkey)) {
      const b = judgeBody(per, doneTurns, cfg);
      if (b.loop) { judged.add(bkey); console.log(`[${point}] ★ S6 定罪 turn=${convicted}`, JSON.stringify(b.detail)); return; }
    }
  }
  // 单轮
  const turn = currentTurn;
  if (turn === null || !per.has(turn)) return;
  const m = per.get(turn);
  const spanMin = (m.firstTs && m.lastTs) ? (m.lastTs - m.firstTs) / 60000 : 0;
  if (spanMin * 60 < cfg.matureSeconds) return;
  const tkey = `t:${turn}`;
  if (judged.has(tkey)) return;
  const v = judgeTurn(m, { ...cfg, ownSessionId: 'replay' });
  if (v.loop) { judged.add(tkey); console.log(`[${point}] ★ 单轮定罪 turn=${turn}`, v.signals.join(','), JSON.stringify(v.detail)); }
}

for (const e of events) {
  if (e.type === 'turn/end') {
    const t = e.data && e.data.turn;
    if (t !== undefined && t !== null) completed.add(t);
    buf.push(e);
    evaluate(`turn${t}/end`);
    continue;
  }
  if (e.type === 'turn/start') { currentTurn = (e.data && e.data.turn) ?? null; buf.push(e); continue; }
  buf.push(e);
  if (e.type === 'tool/result' || e.type === 'assistant/message') evaluate(`${e.type}@turn${currentTurn}`);
}

// 终态汇总
const per = metricsFromEvents(buf);
console.log('--- 终态轮级指标 ---');
for (const [t, m] of [...per.entries()].sort((a, b) => a[0] - b[0])) {
  const spanS = m.firstTs && m.lastTs ? ((m.lastTs - m.firstTs) / 1000).toFixed(0) : '?';
  console.log(`turn ${t}: calls=${m.calls.length} textLen=${m.textLen} span=${spanS}s completed=${completed.has(t)}`);
  const groups = new Map();
  for (const c of m.calls) {
    const k = `${c.name} ${c.args.slice(0, 50)}`;
    groups.set(k, (groups.get(k) || 0) + 1);
  }
  for (const [k, n] of groups) console.log(`   ${n}× ${k}`);
}
console.log('--- 完成 ---');
