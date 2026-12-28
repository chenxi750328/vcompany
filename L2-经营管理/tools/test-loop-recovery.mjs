/**
 * loop-recovery 恢复状态机测试 + 跨实现判据一致性测试（质量流程）
 *
 * 运行：node /home/cx/dptest/tools/test-loop-recovery.mjs
 * 退出码 0 = 全过。
 *
 * 覆盖：
 *  1) dryRun：判为循环但**不产生任何动作**（只记录）
 *  2) 真实模式：调用 cancel({kind:'hook',reason:'loop-recovery/…'},{keepInbox:true}) + 排入结论指令 + 打开无工具窗口
 *  3) 无工具窗口：窗口内 tools/pre-execute 返回 {kind:'deny', reason}
 *  4) 断路器：10 分钟内第 4 次判定 ⇒ 不再动作、只告警
 *  5) 正常轮：零动作（不得误报）
 *  6) enabled=false：只记录
 *  7) 跨实现一致性：同一批真实轮次指标，JS 判据与 Python 判据（tools/loop-detector.py）判定一致
 * 23-27) rearm 对销主路径/防顶撞/无 goal/抛错/无 goals 服务
 * 28-34) A 组补漏：cancel 前已 paused、预算耗尽、goal id 变更、两次定罪序号防抢跑、
 *        部分失败仍销账、多会话隔离、人工解窗后仍对销（语义钉死）
 */
import fs from 'node:fs';

const PLUGIN = '/home/cx/.dsh-02/profiles/web/plugins/loop-recovery.js';
const CORPUS = '/home/cx/dptest/reports/loop-metrics-corpus.json';
const mod = await import(`file://${PLUGIN}?t=${Date.now()}`);

const results = [];
let caseSeq = 0;   // 用例序号：给每个 harness 唯一会话 id
const case_ = (ok, title, detail = '') => results.push([ok, title, detail]);

function harness(config, agentOverride, goalsOverride) {
  const handlers = { session: null, pre: null };
  const calls = { cancel: [], followup: [], notify: 0 };
  const ctx = {
    logger: () => ({ info: () => {}, warn: () => {} }),
    on: (k, f) => {
      if (k === 'session/event') handlers.session = f;
      if (k === 'tools/pre-execute') handlers.pre = f;
      if (k === 'agent/inbox/claimed') handlers.claimed = f;   // CS-SDK：之前 harness 没挂这个事件 ⇒ 测不到
    },
    agents: { get: () => agentOverride || ({
      followup: (m) => calls.followup.push(m),
      cancel: (a, b) => calls.cancel.push([a, b]),
    }) },
  };
  if (goalsOverride) ctx.goals = goalsOverride;   // 不传 = goals 服务缺失（降级路径被全用例顺带覆盖）
  mod.apply(ctx, config);
  // 每个 harness 用**唯一会话 id**：否则 SESSIONS/judged 状态会跨用例泄漏，
  // 后续用例同一轮号会被去重跳过（2026-10-14 发现：第 15 条因此静默不触发）
  caseSeq += 1;
  const session = { id: `session-test-${caseSeq}` };
  return { handlers, calls, session, ctx };
}

// 时间戳：第 i 次调用相隔 40 秒 ⇒ 12 次即跨约 8 分钟（满足"成熟窗口 ≥60s"与"S1 跨度 ≥5 分钟"）
const BASE = Date.now() - 30 * 60 * 1000;
const toolCall = (turn, args, i = 0) => ({ type: 'tool/call', time: BASE + i * 40000, data: { turn, name: 'bash', arguments: JSON.stringify({ command: args }) } });
const toolRes = (turn, text, i = 0) => ({ type: 'tool/result', time: BASE + i * 40000 + 5000, data: { turn, message: { content: [{ type: 'text', text }] } } });
const assistant = (turn, text, i = 12) => ({ type: 'assistant/message', time: BASE + i * 40000, data: { turn, message: { content: text ? [{ type: 'text', text }] : [] } } });

// 退化夹具：同命令同结果 ×12、零正文、跨度 ~8 分钟（对齐新判据 S1：≥9 次、占主导 ≥30%、跨度 ≥5 分钟）
const loopEvents = (turn) => {
  const evs = [];
  for (let i = 0; i < 12; i += 1) { evs.push(toolCall(turn, 'ls reports', i)); evs.push(toolRes(turn, 'same output', i)); }
  evs.push(assistant(turn, '', 12));
  return evs;
};

function feed(h, session, events) {
  h.handlers.session(session, { type: 'turn/start', time: events[0].time, data: { turn: events[0].data.turn } });
  for (const e of events) h.handlers.session(session, e);
}

// 恢复动作腿已 defer 出事件发布周期（2026-10-15 重入修复）⇒ 动作断言前必须等一个 tick
const tick = (ms = 10) => new Promise((r) => setTimeout(r, ms));

// 1) dryRun：判为循环，但零动作
{
  const h = harness({ enabled: true, dryRun: true, log: '/tmp/lr-dry.log' });
  feed(h, h.session, loopEvents(1));
  case_(h.calls.cancel.length === 0 && h.calls.followup.length === 0 && h.calls.notify === 0,
    'dryRun 判为循环但不产生任何动作', JSON.stringify(h.calls));
}

// 2)+3) 真实模式：cancel + followup + 无工具窗口 deny
{
  const h = harness({ enabled: true, dryRun: false, log: '/tmp/lr-live.log', notifySession: '' });
  feed(h, h.session, loopEvents(7));
  await tick();
  const deny = await h.handlers.pre({ agent: { session: h.session }, name: 'bash' }, () => Promise.resolve({ kind: 'allow' }));
  case_(h.calls.cancel.length === 1 && h.calls.cancel[0][0].kind === 'hook'
    && String(h.calls.cancel[0][0].reason || '').includes('loop-recovery/')
    && h.calls.cancel[0][1].keepInbox === true
    && h.calls.followup.length === 1, '真实模式：cancel({kind:hook,reason:loop-recovery/…},{keepInbox:true}) + 排入结论指令',
    JSON.stringify({ cancel: h.calls.cancel, followup: h.calls.followup.length }));
  case_(deny && deny.kind === 'deny' && String(deny.reason).length > 0, '无工具窗口内工具调用被 deny', JSON.stringify(deny));
}

// 4) 断路器：10 分钟内第 4 次 ⇒ 不动作
{
  const h = harness({ enabled: true, dryRun: false, log: '/tmp/lr-cb.log', maxRecoveriesPer10min: 3 });
  const session = { id: 'session-cb' };
  for (let round = 1; round <= 4; round += 1) feed(h, session, loopEvents(round));
  await tick();
  case_(h.calls.cancel.length === 3, '断路器：前 3 次恢复、第 4 次停止自动恢复', `cancel 次数=${h.calls.cancel.length}`);
}

// 5) 正常轮：零动作
{
  const h = harness({ enabled: true, dryRun: false, log: '/tmp/lr-ok.log' });
  const evs = [];
  for (let i = 0; i < 12; i += 1) { evs.push(toolCall(1, `probe ${i}`, i)); evs.push(toolRes(1, `result ${i}`, i)); }
  evs.push(assistant(1, '最终结论：完成', 12));
  feed(h, h.session, evs);
  case_(h.calls.cancel.length === 0 && h.calls.followup.length === 0, '正常轮零动作（不误伤）', JSON.stringify(h.calls));
}

// 6) enabled=false：只记录
{
  const h = harness({ enabled: false, dryRun: false, log: '/tmp/lr-off.log' });
  feed(h, h.session, loopEvents(1));
  case_(h.calls.cancel.length === 0, 'enabled=false 只记录不动手', JSON.stringify(h.calls));
}

// 7) 跨实现一致性：JS 判据 vs Python 判据
{
  const rows = JSON.parse(fs.readFileSync(CORPUS, 'utf8'));
  let mismatches = [];
  for (const r of rows) {
    const m = { calls: r.calls.map((c) => ({ name: c.name, args: c.args, digest: c.digest })),
      textLen: r.textLen, firstTs: r.firstTs, lastTs: r.lastTs };
    const js = mod.judgeTurn(m, { repeatTimes: 3, minCalls: 6, noveltyFloor: 0.3, s4: false });
    if (js.loop !== r.pythonVerdict.loop) mismatches.push(`${r.seat} 轮${r.turn}: js=${js.loop} py=${r.pythonVerdict.loop}`);
  }
  case_(mismatches.length === 0, `跨实现一致性：${rows.length} 轮 JS 与 Python 判定一致`,
    mismatches.slice(0, 3).join(' | '));
}


// 8) C5 归属（CS-SDK 指出）：W1 判决必须归属**最后一个已完成轮**，不得记到新起的进行中轮
{
  const LOGF = '/tmp/lr-attrib.log';
  try { fs.unlinkSync(LOGF); } catch {}
  const h = harness({ enabled: true, dryRun: false, log: LOGF });
  const session = { id: 'session-attrib' };
  const base = Date.now() - 60 * 60 * 1000;
  const evs1 = [];
  for (let i = 0; i < 12; i += 1) {
    evs1.push({ type: 'tool/call', time: base + i * 40000, data: { turn: 1, name: 'bash', arguments: '{"command":"tail -1 /tmp/job.log"}' } });
    evs1.push({ type: 'tool/result', time: base + i * 40000 + 5000, data: { turn: 1, message: { content: [{ type: 'text', text: 'waiting' }] } } });
  }
  evs1.push({ type: 'turn/end', time: base + 12 * 40000, data: { turn: 1, reason: { kind: 'completed' } } });
  feed(h, session, evs1);
  // 立刻起新轮（进行中、0 次调用）——旧实现会把 W1 判决记到这一轮
  h.handlers.session(session, { type: 'turn/start', time: Date.now(), data: { turn: 2 } });
  h.handlers.session(session, { type: 'assistant/message', time: Date.now(), data: { turn: 2, message: { content: [] } } });
  await tick();
  const log = fs.existsSync(LOGF) ? fs.readFileSync(LOGF, 'utf8') : '';
  const hit1 = log.includes('turn=1 ') || log.includes('turn=1 判为循环');
  const hit2 = /turn=2[^0-9]/.test(log);
  case_(h.calls.cancel.length >= 1 && hit1 && !hit2,
    'C5 归属：W1 判决记在已完成轮(1)，不记到进行中的新轮(2)', `cancel=${h.calls.cancel.length} hit1=${hit1} hit2=${hit2}`);
}

// 9) C8 短轮（CS-SDK 指出）：每轮 1 次调用、连刷 ≥12 轮 ⇒ 成熟窗口不得把 W1 一起挡掉
{
  const h = harness({ enabled: true, dryRun: false, log: '/tmp/lr-short.log' });
  const session = { id: 'session-short' };
  const base = Date.now() - 60 * 60 * 1000;
  for (let t = 1; t <= 12; t += 1) {
    h.handlers.session(session, { type: 'turn/start', time: base + t * 3000, data: { turn: t } });
    h.handlers.session(session, { type: 'tool/call', time: base + t * 3000 + 500, data: { turn: t, name: 'bash', arguments: '{"command":"tail -1 /tmp/job.log"}' } });
    h.handlers.session(session, { type: 'tool/result', time: base + t * 3000 + 900, data: { turn: t, message: { content: [{ type: 'text', text: 'waiting' }] } } });
    h.handlers.session(session, { type: 'turn/end', time: base + t * 3000 + 1200, data: { turn: t, reason: { kind: 'completed' } } });
  }
  await tick();
  case_(h.calls.cancel.length >= 1, 'C8 短轮：每轮 1 次调用连刷 12 轮 ⇒ W1 在线命中（不再被成熟窗口挡掉）',
    `cancel=${h.calls.cancel.length}`);
}


// 10) CS-SDK 建议的组合夹具：12 轮短调用已完成 + 再起第 13 轮 ⇒ 日志必须写 turn=12、不写 turn=13
{
  const LOGF = '/tmp/lr-combo.log';
  try { fs.unlinkSync(LOGF); } catch {}
  const h = harness({ enabled: true, dryRun: false, log: LOGF });
  const session = { id: 'session-combo' };
  const base = Date.now() - 60 * 60 * 1000;
  for (let t = 1; t <= 12; t += 1) {
    h.handlers.session(session, { type: 'turn/start', time: base + t * 3000, data: { turn: t } });
    h.handlers.session(session, { type: 'tool/call', time: base + t * 3000 + 500, data: { turn: t, name: 'bash', arguments: '{"command":"zstd -dc /home/cx/.dsh-02/sessions/x/session.v4.jsonl.zstd"}' } });
    h.handlers.session(session, { type: 'tool/result', time: base + t * 3000 + 900, data: { turn: t, message: { content: [{ type: 'text', text: 'waiting' }] } } });
    h.handlers.session(session, { type: 'turn/end', time: base + t * 3000 + 1200, data: { turn: t, reason: { kind: 'completed' } } });
  }
  h.handlers.session(session, { type: 'turn/start', time: Date.now(), data: { turn: 13 } });
  h.handlers.session(session, { type: 'assistant/message', time: Date.now(), data: { turn: 13, message: { content: [] } } });
  await tick();
  const log = fs.existsSync(LOGF) ? fs.readFileSync(LOGF, 'utf8') : '';
  case_(h.calls.cancel.length >= 1 && log.includes('turn=12') && !/turn=13[^0-9]/.test(log),
    'CS-SDK 组合夹具：12 短轮 + 第13轮 ⇒ 记 turn=12、不记 turn=13', `cancel=${h.calls.cancel.length} log=${log.slice(-90)}`);
}

// 11) deny 范围（CS-SDK 指出"旋钮没接上"）：只禁 bash 时，read/grep 不得被拦
{
  const h = harness({ enabled: true, dryRun: false, denyOnlyTools: ['bash'], log: '/tmp/lr-deny.log' });
  feed(h, h.session, loopEvents(3));
  const denyBash = await h.handlers.pre({ agent: { session: h.session }, name: 'bash' }, () => Promise.resolve({ kind: 'allow' }));
  const allowRead = await h.handlers.pre({ agent: { session: h.session }, name: 'read' }, () => Promise.resolve({ kind: 'allow' }));
  const allowGrep = await h.handlers.pre({ agent: { session: h.session }, name: 'grep' }, () => Promise.resolve({ kind: 'allow' }));
  case_(denyBash.kind === 'deny' && allowRead.kind === 'allow' && allowGrep.kind === 'allow',
    'deny 范围：只禁 bash 时 read/grep 不被拦（保留取证能力）',
    `bash=${denyBash.kind} read=${allowRead.kind} grep=${allowGrep.kind}`);
}

// 12) H2 自指涉门控（按 CS-SDK §9 的探针口径）
{
  const SID = 'session-a8d9c16f-b827-4394-9c1c-78d068382b75';
  const mk = (cmd) => {
    const evs = [];
    for (let i = 0; i < 12; i += 1) {
      evs.push({ type: 'tool/call', time: 1000 + i * 40000, data: { turn: 1, name: 'bash', arguments: JSON.stringify({ command: cmd }) } });
      evs.push({ type: 'tool/result', time: 1000 + i * 40000, data: { turn: 1, message: { content: [{ type: 'text', text: `line ${i}` }] } } });
    }
    return mod.metricsFromEvents(evs).get(1);
  };
  const cfg = { selfRefOnly: true, ownSessionId: SID };
  const probes = [
    [`zstd -dc /home/cx/.dsh-02/sessions/--home-cx-dptest--/${SID}/session.v4.jsonl.zstd`, true],
    ['zstd -dc /home/cx/.dsh-02/sessions/--home-cx-dptest--/session-f38ab9e2-dd13-48d5-b6e5-2919ba0fb2a6/session.v4.jsonl.zstd', false],
    [`cat /tmp/${SID}-extract.jsonl`, false],
    ['rg a8d9c16f reports/*.jsonl', false],
    [`ls /home/cx/.dsh-02/sessions/ | rg ${SID}`, false],
  ];
  const bad = probes.filter(([cmd, expect]) => mod.judgeTurn(mk(cmd), cfg).signals.includes('S5') !== expect);
  case_(bad.length === 0, 'H2 门控：CS-SDK 的 5 条探针全部符合（含"读他人日志不判"）', bad.map(([c]) => c.slice(0, 40)).join(' | '));
}


// 13) CS-SDK 建议：人工输入（source.kind=user）必须解除无工具窗口
{
  const h = harness({ enabled: true, dryRun: false, denyOnlyTools: ['bash'], log: '/tmp/lr-user.log' });
  feed(h, h.session, loopEvents(5));
  const before = await h.handlers.pre({ agent: { session: h.session }, name: 'bash' }, () => Promise.resolve({ kind: 'allow' }));
  h.handlers.claimed({ agent: { session: h.session }, message: { source: { kind: 'user' } } });
  const after = await h.handlers.pre({ agent: { session: h.session }, name: 'bash' }, () => Promise.resolve({ kind: 'allow' }));
  case_(before.kind === 'deny' && after.kind === 'allow',
    '人工输入解除无工具窗口：触发后 bash 被拦，收到真人消息后放行', `before=${before.kind} after=${after.kind}`);
}

// 14) CS-SDK 第 6 条探针 + 变体（都不得判 S5）
{
  const SID = 'session-a8d9c16f-b827-4394-9c1c-78d068382b75';
  const mk = (cmd) => {
    const evs = [];
    for (let i = 0; i < 12; i += 1) {
      evs.push({ type: 'tool/call', time: 1000 + i * 40000, data: { turn: 1, name: 'bash', arguments: JSON.stringify({ command: cmd }) } });
      evs.push({ type: 'tool/result', time: 1000 + i * 40000, data: { turn: 1, message: { content: [{ type: 'text', text: `line ${i}` }] } } });
    }
    return mod.metricsFromEvents(evs).get(1);
  };
  const cfg = { selfRefOnly: true, ownSessionId: SID };
  const variants = [
    `read reports/${SID}.md`,                         // CS-SDK 第 6 条
    `${SID}.jsonl`,                                   // filename-only
    `python3 tools/feishu-bridge/reply-im.py --session ${SID}`,   // session-mail
  ];
  const bad = variants.filter((c) => mod.judgeTurn(mk(c), cfg).signals.includes('S5'));
  case_(bad.length === 0, 'H2 第6探针+变体：read reports/<sid>.md ｜ filename-only ｜ session-mail ⇒ 均不判 S5',
    bad.join(' | '));
}

// 15) C15 后半段（CS-SDK 指出未接入）：主导占比 ≥0.8 且主导工具非 bash ⇒ 范围收窄到该工具
{
  const h = harness({ enabled: true, dryRun: false, denyOnlyTools: ['bash'], narrowDenyToDominant: true,
    denyDominantShare: 0.8, log: '/tmp/lr-narrow.log' });
  const evs = [];
  for (let i = 0; i < 12; i += 1) {
    evs.push({ type: 'tool/call', time: 1000 + i * 40000, data: { turn: 1, name: 'grep', arguments: '{"pattern":"x","path":"y"}' } });
    evs.push({ type: 'tool/result', time: 1000 + i * 40000 + 5000, data: { turn: 1, message: { content: [{ type: 'text', text: 'same' }] } } });
  }
  feed(h, h.session, evs);
  const denyGrep = await h.handlers.pre({ agent: { session: h.session }, name: 'grep' }, () => Promise.resolve({ kind: 'allow' }));
  const allowBash = await h.handlers.pre({ agent: { session: h.session }, name: 'bash' }, () => Promise.resolve({ kind: 'allow' }));
  case_(denyGrep.kind === 'deny' && allowBash.kind === 'allow',
    'narrow 主导收窄：主导工具 grep（占比 100%）⇒ 拦 grep、不拦 bash', `grep=${denyGrep.kind} bash=${allowBash.kind}`);
}

// 16) CS-SDK §10：CS-SDK/CS-CLI/CS-BRG 席位豁免 —— 判为循环也不动作
{
  const h = harness({ enabled: true, dryRun: false, log: '/tmp/lr-excl.log' });
  const sdk = { id: 'session-a8d9c16f-b827-4394-9c1c-78d068382b75' };
  feed(h, sdk, loopEvents(1));
  case_(h.calls.cancel.length === 0, '席位豁免：CS-SDK 会话判为循环也不中断（仅记录）', `cancel=${h.calls.cancel.length}`);
}

// 17) 名单制（总裁 2026-10-15 裁）：includeSessions 非空 ⇒ 名册外不动作、名册内动作
{
  const h = harness({ enabled: true, dryRun: false, log: '/tmp/lr-incl.log', includeSessions: ['session-f38ab9e2'] });
  feed(h, { id: 'session-cf600dc4-5161-4f58-baf0-a7d367b445e8' }, loopEvents(1));   // DP：名册外
  case_(h.calls.cancel.length === 0, '名单制：名册外会话判为循环也不动作（仅记录）', `cancel=${h.calls.cancel.length}`);
  const h2 = harness({ enabled: true, dryRun: false, log: '/tmp/lr-incl2.log', includeSessions: ['session-f38ab9e2'] });
  feed(h2, { id: 'session-f38ab9e2-dd13-48d5-b6e5-2919ba0fb2a6' }, loopEvents(1));   // QWFN1010：名册内
  await tick();
  case_(h2.calls.cancel.length === 1, '名单制：名册内会话判为循环即中断恢复', `cancel=${h2.calls.cancel.length}`);
}

// 18) W1 收窄（CS-SDK §11.3）：跨轮定罪的主导工具是 grep ⇒ 拦 grep、不拦 bash
{
  const h = harness({ enabled: true, dryRun: false, denyOnlyTools: ['bash'], narrowDenyToDominant: true,
    denyDominantShare: 0.8, log: '/tmp/lr-w1narrow.log' });
  const session = { id: 'session-w1narrow' };
  const base = Date.now() - 60 * 60 * 1000;
  for (let t = 1; t <= 12; t += 1) {
    h.handlers.session(session, { type: 'turn/start', time: base + t * 3000, data: { turn: t } });
    h.handlers.session(session, { type: 'tool/call', time: base + t * 3000 + 500, data: { turn: t, name: 'grep', arguments: '{"pattern":"x","path":"y"}' } });
    h.handlers.session(session, { type: 'tool/result', time: base + t * 3000 + 900, data: { turn: t, message: { content: [{ type: 'text', text: 'same' }] } } });
    h.handlers.session(session, { type: 'turn/end', time: base + t * 3000 + 1200, data: { turn: t, reason: { kind: 'completed' } } });
  }
  await tick();
  const denyGrep = await h.handlers.pre({ agent: { session }, name: 'grep' }, () => Promise.resolve({ kind: 'allow' }));
  const allowBash = await h.handlers.pre({ agent: { session }, name: 'bash' }, () => Promise.resolve({ kind: 'allow' }));
  case_(h.calls.cancel.length === 1 && denyGrep.kind === 'deny' && allowBash.kind === 'allow',
    'W1 收窄：12 轮跨轮定罪主导 grep（占比 100%）⇒ 拦 grep、不拦 bash',
    `cancel=${h.calls.cancel.length} grep=${denyGrep.kind} bash=${allowBash.kind}`);
}

// 19) W1 收窄退回：窗口主导占比 <0.8 ⇒ 退回 denyOnlyTools（与单轮 C15 口径一致）
{
  const h = harness({ enabled: true, dryRun: false, denyOnlyTools: ['bash'], narrowDenyToDominant: true,
    denyDominantShare: 0.8, log: '/tmp/lr-w1fallback.log' });
  const session = { id: 'session-w1fallback' };
  const base = Date.now() - 60 * 60 * 1000;
  for (let t = 1; t <= 12; t += 1) {
    h.handlers.session(session, { type: 'turn/start', time: base + t * 3000, data: { turn: t } });
    if (t <= 10) {   // 10 次同 grep：够 windowSameActionMin(10)，但占比 10/14=0.71 <0.8
      h.handlers.session(session, { type: 'tool/call', time: base + t * 3000 + 500, data: { turn: t, name: 'grep', arguments: '{"pattern":"x","path":"y"}' } });
      h.handlers.session(session, { type: 'tool/result', time: base + t * 3000 + 900, data: { turn: t, message: { content: [{ type: 'text', text: 'same' }] } } });
    } else if (t === 11) {   // 3 次异参 bash
      for (let i = 0; i < 3; i += 1) {
        h.handlers.session(session, { type: 'tool/call', time: base + t * 3000 + 500 + i * 100, data: { turn: t, name: 'bash', arguments: `{"command":"probe ${i}"}` } });
        h.handlers.session(session, { type: 'tool/result', time: base + t * 3000 + 550 + i * 100, data: { turn: t, message: { content: [{ type: 'text', text: `r${i}` }] } } });
      }
    } else {   // 1 次 read（被定罪轮自身须零正文且 ≥1 次调用：C14 锚定）
      h.handlers.session(session, { type: 'tool/call', time: base + t * 3000 + 500, data: { turn: t, name: 'read', arguments: '{"path":"/tmp/a"}' } });
      h.handlers.session(session, { type: 'tool/result', time: base + t * 3000 + 900, data: { turn: t, message: { content: [{ type: 'text', text: 'doc' }] } } });
    }
    h.handlers.session(session, { type: 'turn/end', time: base + t * 3000 + 1200, data: { turn: t, reason: { kind: 'completed' } } });
  }
  await tick();
  const denyBash = await h.handlers.pre({ agent: { session }, name: 'bash' }, () => Promise.resolve({ kind: 'allow' }));
  const allowGrep = await h.handlers.pre({ agent: { session }, name: 'grep' }, () => Promise.resolve({ kind: 'allow' }));
  case_(h.calls.cancel.length >= 1 && denyBash.kind === 'deny' && allowGrep.kind === 'allow',
    'W1 收窄退回：主导占比 <0.8 ⇒ 退回只禁 bash（拦 bash、不拦 grep；第 11/12 轮各判一次属正常）',
    `cancel=${h.calls.cancel.length} bash=${denyBash.kind} grep=${allowGrep.kind}`);
}

// 20) 0.2 inject 契约回归（2026-10-15 13:31 线上事故：inject=[] ⇒ cordis 拒给 ctx.agents
//     ⇒ cancel/注入腿失败、仅 deny 腿生效；本 harness 的 mock ctx 不强制该契约，故显式钉死）
case_(Array.isArray(mod.inject) && mod.inject.includes('agents') && mod.inject.includes('goals'),
  'inject 契约：模块级声明 agents + goals 服务（cancel/注入腿 + rearm 对销腿的前置）', JSON.stringify(mod.inject));

// 21) 重入回归（2026-10-15 15:31 线上事故：同步 followup 撞 append 重入保护 ⇒ 恢复全灭）
//     修复钉死：cancel 先于注入；注入同步抛错不影响 cancel；注入退避重试后成功
{
  const LOGF = '/tmp/lr-reenter.log';
  try { fs.unlinkSync(LOGF); } catch {}
  const order = [];
  let fAttempts = 0;
  const agent = {
    cancel: () => { order.push('cancel'); },
    followup: () => {
      fAttempts += 1; order.push('followup');
      if (fAttempts === 1) throw new Error('session append cannot reenter while another append is being published');
    },
  };
  const h = harness({ enabled: true, dryRun: false, log: LOGF, recoverRetries: 3, recoverRetryMs: 1 }, agent);
  feed(h, h.session, loopEvents(21));
  await tick(50);
  const log = fs.existsSync(LOGF) ? fs.readFileSync(LOGF, 'utf8') : '';
  case_(order[0] === 'cancel' && fAttempts === 2 && log.includes('恢复动作失败(第1次·注入)') && log.includes('恢复动作第 2 次成功'),
    '重入回归：注入同步抛 reentry ⇒ cancel 已先执行、注入重试第 2 次成功', `order=${JSON.stringify(order)}`);
}

// 22) 恢复动作持续失败 ⇒ 撤回 judged 标记，判罪器对同一轮可复火（防"判过一次就装死"）
{
  const LOGF = '/tmp/lr-rearm.log';
  try { fs.unlinkSync(LOGF); } catch {}
  const agent = { cancel: () => { throw new Error('down'); }, followup: () => { throw new Error('down'); } };
  const h = harness({ enabled: true, dryRun: false, log: LOGF, recoverRetries: 2, recoverRetryMs: 1 }, agent);
  const session = { id: 'session-rearm' };
  feed(h, session, loopEvents(31));
  await tick(80);
  const fired1 = ((fs.existsSync(LOGF) ? fs.readFileSync(LOGF, 'utf8') : '').match(/判为循环/g) || []).length;
  feed(h, session, loopEvents(31));   // 同一轮号再喂一次：judged 已撤回 ⇒ 必须复火
  await tick(80);
  const log = fs.existsSync(LOGF) ? fs.readFileSync(LOGF, 'utf8') : '';
  const fired2 = (log.match(/判为循环/g) || []).length;
  case_(log.includes('恢复动作最终失败') && fired1 >= 1 && fired2 > fired1,
    '恢复最终失败 ⇒ 撤回 judged 标记，同一轮可复火', `fired1=${fired1} fired2=${fired2}`);
}

// 23) rearm 对销主路径：active+armed(R5) → 驱动器联动 paused(R6) ⇒ 到期 resume 一次、
//     ref 用当前 revision(6)、不发兜底消息（评审件 §5 用例 2）
{
  let view = { id: 'g-1', revision: 5, phase: 'active', activation: 'armed', roundsStarted: 3, maxGoalRounds: 50 };
  const resumeCalls = [];
  const goals = {
    get: () => view,
    resume: (a, ref) => { resumeCalls.push(ref); view = { ...view, revision: view.revision + 1, phase: 'active', activation: 'armed' }; },
  };
  const h = harness({ enabled: true, dryRun: false, log: '/tmp/lr-rearm-main.log', denyToolsMinutes: 0.002 }, undefined, goals);
  feed(h, h.session, loopEvents(41));
  await tick();   // cancel + 快照 R5（recover 腿 setTimeout 0）
  view = { ...view, revision: 6, phase: 'paused', activation: 'disarmed' };   // 模拟 goal-round-driver 联动 pause
  await tick(400);   // 禁窗 0.002min=120ms 到期 ⇒ 对销腿
  case_(h.calls.cancel.length === 1 && resumeCalls.length === 1
    && resumeCalls[0].id === 'g-1' && resumeCalls[0].revision === 6
    && h.calls.followup.length === 1,
    'rearm 对销：到期复核 paused 且 revision 恰 +1 ⇒ resume 一次、ref 用当前 revision、不发兜底消息',
    `resume=${JSON.stringify(resumeCalls)} followup=${h.calls.followup.length}`);
}

// 24) revision 已 >快照+1（总裁/模型期间动过 goal）⇒ 不对销，发兜底驱动消息（评审件 §5 用例 3）
{
  let view = { id: 'g-1', revision: 5, phase: 'active', activation: 'armed', roundsStarted: 3, maxGoalRounds: 50 };
  const resumeCalls = [];
  const goals = { get: () => view, resume: (a, ref) => { resumeCalls.push(ref); } };
  const h = harness({ enabled: true, dryRun: false, log: '/tmp/lr-rearm-stale.log', denyToolsMinutes: 0.002 }, undefined, goals);
  feed(h, h.session, loopEvents(43));
  await tick();
  view = { ...view, revision: 7, phase: 'paused', activation: 'disarmed' };   // 中间多了一次变化（非本次 pause）
  await tick(400);
  case_(resumeCalls.length === 0 && h.calls.followup.length === 2,
    'rearm 防顶撞：revision >快照+1（总裁/模型已动过）⇒ 不 resume，发兜底驱动消息',
    `resume=${resumeCalls.length} followup=${h.calls.followup.length}`);
}

// 25) cancel 前无 goal（goals.get 返回 undefined）⇒ 不 resume，到期发兜底驱动消息（评审件 §5 用例 4）
{
  let resumeN = 0;
  const goals = { get: () => undefined, resume: () => { resumeN += 1; } };
  const h = harness({ enabled: true, dryRun: false, log: '/tmp/lr-rearm-nogoal.log', denyToolsMinutes: 0.002 }, undefined, goals);
  feed(h, h.session, loopEvents(45));
  await tick(400);
  case_(h.calls.cancel.length === 1 && resumeN === 0 && h.calls.followup.length === 2,
    'rearm 无 goal：cancel 前无 goal ⇒ 不 resume，到期发兜底驱动消息',
    `cancel=${h.calls.cancel.length} resume=${resumeN} followup=${h.calls.followup.length}`);
}

// 26) resume 抛错（GOAL_STALE_REVISION）⇒ catch 住、发兜底消息、插件存活（评审件 §5 用例 5）
{
  let view = { id: 'g-1', revision: 5, phase: 'active', activation: 'armed', roundsStarted: 3, maxGoalRounds: 50 };
  const goals = {
    get: () => view,
    resume: () => { throw new Error('stale goal ref "g-1" revision 6; current is "g-1" revision 8 (GOAL_STALE_REVISION)'); },
  };
  const LOGF = '/tmp/lr-rearm-throw.log';
  try { fs.unlinkSync(LOGF); } catch {}
  const h = harness({ enabled: true, dryRun: false, log: LOGF, denyToolsMinutes: 0.002 }, undefined, goals);
  feed(h, h.session, loopEvents(47));
  await tick();
  view = { ...view, revision: 6, phase: 'paused', activation: 'disarmed' };
  await tick(400);
  const log = fs.existsSync(LOGF) ? fs.readFileSync(LOGF, 'utf8') : '';
  case_(h.calls.followup.length === 2 && log.includes('goal resume 抛错'),
    'rearm 抛错兜底：resume 抛 GOAL_STALE_REVISION ⇒ catch + 兜底消息，插件存活',
    `followup=${h.calls.followup.length} logHasThrow=${log.includes('goal resume 抛错')}`);
}

// 27) goals 服务缺失（inject 降级场景）⇒ cancel(hook) 照跑，到期兜底消息，全流程不 crash（评审件 §5 用例 6）
{
  const h = harness({ enabled: true, dryRun: false, log: '/tmp/lr-rearm-nosvc.log', denyToolsMinutes: 0.002 });
  feed(h, h.session, loopEvents(49));
  await tick(400);
  case_(h.calls.cancel.length === 1 && h.calls.cancel[0][0].kind === 'hook' && h.calls.followup.length === 2,
    'rearm 无 goals 服务：cancel(hook) 照跑，到期发兜底驱动消息，全流程不 crash',
    `cancel=${h.calls.cancel.length} followup=${h.calls.followup.length}`);
}

// 28) A1 防顶撞·前置：cancel 前 goal 已是 paused（总裁先按的停）⇒ 快照记 null ⇒ 到期绝不 resume、发兜底
{
  const view = { id: 'g-1', revision: 5, phase: 'paused', activation: 'disarmed', roundsStarted: 3, maxGoalRounds: 50 };
  let resumeN = 0;
  const goals = { get: () => view, resume: () => { resumeN += 1; } };
  const h = harness({ enabled: true, dryRun: false, log: '/tmp/lr-rearm-prepaused.log', denyToolsMinutes: 0.002 }, undefined, goals);
  feed(h, h.session, loopEvents(51));
  await tick(400);
  case_(h.calls.cancel.length === 1 && resumeN === 0 && h.calls.followup.length === 2,
    'rearm 防顶撞·前置：cancel 前 goal 已 paused（总裁先停的）⇒ 不快照、到期不 resume、发兜底',
    `cancel=${h.calls.cancel.length} resume=${resumeN} followup=${h.calls.followup.length}`);
}

// 29) A2 预算耗尽：roundsStarted=maxGoalRounds ⇒ 不硬闯 GOAL_INVALID_TRANSITION、走兜底
{
  let view = { id: 'g-1', revision: 5, phase: 'active', activation: 'armed', roundsStarted: 50, maxGoalRounds: 50 };
  let resumeN = 0;
  const goals = { get: () => view, resume: () => { resumeN += 1; } };
  const h = harness({ enabled: true, dryRun: false, log: '/tmp/lr-rearm-budget.log', denyToolsMinutes: 0.002 }, undefined, goals);
  feed(h, h.session, loopEvents(53));
  await tick();
  view = { ...view, revision: 6, phase: 'paused', activation: 'disarmed' };
  await tick(400);
  case_(resumeN === 0 && h.calls.followup.length === 2,
    'rearm 预算耗尽：roundsStarted=maxGoalRounds ⇒ 不 resume、发兜底',
    `resume=${resumeN} followup=${h.calls.followup.length}`);
}

// 30) A3 身份不符：到期时 goal id 已变（期间旧 goal 完成/新建）⇒ 不 resume、走兜底
{
  let view = { id: 'g-1', revision: 5, phase: 'active', activation: 'armed', roundsStarted: 3, maxGoalRounds: 50 };
  let resumeN = 0;
  const goals = { get: () => view, resume: () => { resumeN += 1; } };
  const h = harness({ enabled: true, dryRun: false, log: '/tmp/lr-rearm-idchg.log', denyToolsMinutes: 0.002 }, undefined, goals);
  feed(h, h.session, loopEvents(55));
  await tick();
  view = { id: 'g-2', revision: 6, phase: 'paused', activation: 'disarmed', roundsStarted: 0, maxGoalRounds: 50 };
  await tick(400);
  case_(resumeN === 0 && h.calls.followup.length === 2,
    'rearm 身份不符：到期 goal id 已变（g-1→g-2）⇒ 不 resume、发兜底',
    `resume=${resumeN} followup=${h.calls.followup.length}`);
}

// 31) A4 序号防抢跑：两次连续定罪 ⇒ 旧腿被 rearmSeq 废掉，只有新腿跑（resume 恰 1 次）
{
  let view = { id: 'g-1', revision: 5, phase: 'active', activation: 'armed', roundsStarted: 3, maxGoalRounds: 50 };
  const resumeCalls = [];
  const goals = { get: () => view, resume: (a, ref) => { resumeCalls.push(ref); } };
  const h = harness({ enabled: true, dryRun: false, log: '/tmp/lr-rearm-seq.log', denyToolsMinutes: 0.01 }, undefined, goals);
  feed(h, h.session, loopEvents(61));
  await tick();   // 第一次定罪：cancel + 快照 R5，注册腿①（600ms 后到点）
  view = { ...view, revision: 6, phase: 'paused', activation: 'disarmed' };
  feed(h, h.session, loopEvents(62));   // 第二轮号再判一次 ⇒ 注册腿②、腿①作废
  await tick();
  await tick(900);   // 两条腿都到点；腿①须静默退役
  case_(h.calls.cancel.length === 2 && resumeCalls.length === 1 && resumeCalls[0].revision === 6,
    'rearm 序号：两次定罪旧腿不抢跑（cancel×2、resume 恰 1 次、ref 用当前 revision）',
    `cancel=${h.calls.cancel.length} resume=${JSON.stringify(resumeCalls)}`);
}

// 32) A5 部分失败仍销账：cancel 成功但注入持续失败 ⇒ 恢复宣告失败，但到期仍须 rearm
//     （cancel 真发生了、goal 真被 pause 了——这笔账不销，goal 永远停着）
{
  let view = { id: 'g-1', revision: 5, phase: 'active', activation: 'armed', roundsStarted: 3, maxGoalRounds: 50 };
  let cancelN = 0;
  const resumeCalls = [];
  const goals = { get: () => view, resume: (a, ref) => { resumeCalls.push(ref); } };
  const agent = { cancel: () => { cancelN += 1; }, followup: () => { throw new Error('session append cannot reenter'); } };
  const LOGF = '/tmp/lr-rearm-partial.log';
  try { fs.unlinkSync(LOGF); } catch {}
  const h = harness({ enabled: true, dryRun: false, log: LOGF, denyToolsMinutes: 0.002, recoverRetries: 2, recoverRetryMs: 1 }, agent, goals);
  feed(h, h.session, loopEvents(57));
  await tick();
  view = { ...view, revision: 6, phase: 'paused', activation: 'disarmed' };
  await tick(400);
  const log = fs.existsSync(LOGF) ? fs.readFileSync(LOGF, 'utf8') : '';
  case_(cancelN >= 1 && resumeCalls.length === 1 && log.includes('恢复动作最终失败'),
    'rearm 部分失败：cancel 成功但注入持续失败 ⇒ 恢复宣告失败，到期仍 rearm 销账',
    `cancel=${cancelN} resume=${resumeCalls.length} logged=${log.includes('恢复动作最终失败')}`);
}

// 33) A6 多会话隔离：两会话交错定罪，A 有 goal 被对销、B 无 goal 走兜底，快照不串台
{
  const h = harness({ enabled: true, dryRun: false, log: '/tmp/lr-rearm-2sid.log', denyToolsMinutes: 0.002 });
  const agents = {
    'sid-A': { followup: () => h.calls.followup.push('A'), cancel: () => h.calls.cancel.push(['A']) },
    'sid-B': { followup: () => h.calls.followup.push('B'), cancel: () => h.calls.cancel.push(['B']) },
  };
  const views = {
    'sid-A': { id: 'g-A', revision: 5, phase: 'active', activation: 'armed', roundsStarted: 1, maxGoalRounds: 50 },
    'sid-B': undefined,
  };
  h.ctx.agents = { get: (sid) => agents[sid] };   // harness 默认 agents.get 不分 sid，按需替换（同 case20 的 mock 豁免口径）
  const resumeCalls = [];
  h.ctx.goals = {
    get: (agent) => views[agent === agents['sid-A'] ? 'sid-A' : 'sid-B'],
    resume: (a, ref) => { resumeCalls.push(ref); },
  };
  feed(h, { id: 'sid-A' }, loopEvents(71));
  feed(h, { id: 'sid-B' }, loopEvents(81));
  await tick();
  views['sid-A'] = { ...views['sid-A'], revision: 6, phase: 'paused', activation: 'disarmed' };
  await tick(400);
  case_(h.calls.cancel.length === 2 && resumeCalls.length === 1 && resumeCalls[0].id === 'g-A',
    '多会话隔离：A 有 goal 被对销（g-A）、B 无 goal 走兜底，快照不串台',
    `cancel=${h.calls.cancel.length} resume=${JSON.stringify(resumeCalls)}`);
}

// 34) A7 新钉语义点：总裁禁窗内发话解 deny（case13）后，到期仍对销 pause
//     ——发话 ≠ 要 goal 停着；若总裁真要它停着，他会再 pause 一次（revision 再 +1 ⇒ 对销条件自动失效）
{
  let view = { id: 'g-1', revision: 5, phase: 'active', activation: 'armed', roundsStarted: 1, maxGoalRounds: 50 };
  const resumeCalls = [];
  const goals = { get: () => view, resume: (a, ref) => { resumeCalls.push(ref); } };
  const h = harness({ enabled: true, dryRun: false, log: '/tmp/lr-rearm-userlift.log', denyToolsMinutes: 0.002 }, undefined, goals);
  feed(h, h.session, loopEvents(59));
  await tick();
  view = { ...view, revision: 6, phase: 'paused', activation: 'disarmed' };
  h.handlers.claimed({ agent: { session: h.session }, message: { source: { kind: 'user' } } });   // 总裁窗内发话 ⇒ deny 解除
  await tick(400);
  case_(resumeCalls.length === 1 && resumeCalls[0].revision === 6,
    'rearm 与人工解窗并存：总裁窗内发话解 deny，到期仍对销 pause（发话≠要 goal 停着）',
    `resume=${JSON.stringify(resumeCalls)}`);
}

let bad = 0;
for (const [ok, title, detail] of results) {
  if (!ok) bad += 1;
  console.log(`  ${ok ? '✅' : '✗ '} ${title}${ok ? '' : `   [${detail}]`}`);
}
console.log(`\n  ${results.length - bad}/${results.length} 项通过`);
process.exit(bad ? 1 : 0);
