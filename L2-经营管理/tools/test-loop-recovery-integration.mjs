/**
 * loop-recovery 集成测试 —— 真 dsh-goal / 真 cordis / 真会话日志回放
 *
 * 运行：node /home/cx/dptest/tools/test-loop-recovery-integration.mjs
 * 退出码 0 = 全过。
 *
 * 与 test-loop-recovery.mjs（35 项，全 mock）的分工：本文件把「mock 抄错了也测不出来」
 * 的三层换成真家伙——
 *
 *  L1 真 dsh-goal 语义（不经插件，纯服务 + 真 projection fold）：
 *     1) create→pause→resume 的 revision 链 1→2→3 与 activation armed→disarmed→armed
 *        （插件快照/复核条件依赖的真实语义，mock 只是"我以为"）
 *     2) 真实错误码：stale ref ⇒ GOAL_STALE_REVISION；armed 上重复 resume ⇒ GOAL_INVALID_TRANSITION
 *     3) 预算守卫：roundsStarted 经真 user/message 回合事件折到 maxGoalRounds ⇒ resume 抛
 *     4) R+1 硬不变量：手工 goal/change 跳号（revision+2）⇒ 真 fold 置 failure ⇒ get 抛
 *        「goal replay failed」——rearm 条件「revision 恰=快照+1」的地基，mock 证不了
 *
 *  L2 真 cordis 装配 + 真 dsh-goal 全链路（插件在真总线上跑）：
 *     5) inject 真实解析：插件 ctx.goals 就是 GoalService 实例（不是字符串断言）
 *     6) 主路径：真事件总线喂循环事件 ⇒ cancel(hook) ⇒ 模拟驱动器腿（真 goals.pause）
 *        ⇒ 禁窗到期插件 rearm 调真 resume ⇒ 真服务终态 rev3 active+armed，无兜底消息
 *     7) 防顶撞（真语义版）：cancel 后真服务连走 pause→resume→pause（revision +3）
 *        ⇒ 插件复核 revision≠快照+1 ⇒ 真服务保持 paused、不 resume、发兜底
 *
 *  L3 真日志回放（QWFN1010 session-f38ab9e2 真实事件流，全量解析 51,755 条）：
 *     8) 复现今天五次真实定罪：turns 960 / 966 / 973 / 982 / 985（线上 loop-recovery.log 为证）
 *     9) 健康控制段零误报：turns 1-8 与 700-707（约 2000+ 真实事件）无一定罪
 *    10) 回放全程插件不抛异常；定罪闭合于线上记录 ∪ S6 持续窗；断路器限流 cancel=3
 *
 *  L4 真日志 × 真 dsh-goal 的 rearm 对销（QWFN1010 现场，前缀全量精确折叠）：
 *    11) 现场核对：真事件流定罪 turn973 ⇒ cancel(hook)×1；真 pause 落盘 paused/disarmed
 *    12) 正路径对销：快照(rev14)→真 pause(rev15)→插件调真 resume ⇒ rev16 active+armed
 *        ——自动复现总裁 16:20 的人工 resume（真日志 seq 51424），无兜底消息
 *    13) 反路径：全量真实流（含总裁真 resume rev16/17、982 真 pause rev18）⇒ 插件不改写
 *        历史：resume spy=0、终态≡无插件平行世界、只走兜底
 *
 *  L5 属性/模糊测试（确定性 PRNG mulberry32(20261016)）：
 *    14) 200 条随机健康流（参数/结果互异）⇒ 零定罪；垃圾形状事件 ⇒ 零抛出
 *    15) 50 条归一化等价复读流（随机时间戳/hex/小数噪声）⇒ 100% 定罪（漏报属性）
 */
import fs from 'node:fs';
import { execFileSync } from 'node:child_process';
import { Context } from 'file:///home/cx/.local/dsh-02/node_modules/@deepseek-ai/cordis/lib/index.js';
import { GoalService, goalProjectionDefinition as goalDef } from 'file:///home/cx/.local/dsh-02/node_modules/@deepseek-ai/dsh-goal/lib/index.js';

const PLUGIN = '/home/cx/.dsh-02/profiles/web/plugins/loop-recovery.js';
const QWFN_LOG = '/home/cx/.dsh-02/sessions/--home-cx-dptest--/session-f38ab9e2-dd13-48d5-b6e5-2919ba0fb2a6/session.v4.jsonl.zstd';
const mod = await import(`file://${PLUGIN}?t=${Date.now()}`);

const results = [];
const case_ = (ok, title, detail = '') => results.push([ok, title, detail]);
const tick = (ms = 10) => new Promise((r) => setTimeout(r, ms));

/* ---------- 共享世界：真 cordis Context + 真 GoalService + 真 projection fold ---------- */
function makeWorld() {
  const ctx = new Context();
  const states = new WeakMap();
  ctx.provide('sessionProjections', {
    register() {},
    stateOf(s) {
      let st = states.get(s);
      if (!st) { st = goalDef.init(); states.set(s, st); }
      return st;
    },
  });
  const byId = new Map();
  ctx.provide('agents', { get: (id) => byId.get(id) });
  const goals = new GoalService(ctx, {});   // cordis Service 基类自动把 'goals' 挂到 ctx
  const mkAgent = (label) => {
    const session = {
      id: `sid-${label}`, seq: 0, agentRef: null,
      append(type, data) {
        const event = { type, seq: session.seq, time: Date.now(), data };
        session.seq += 1;
        states.set(session, goalDef.apply(ctx.sessionProjections.stateOf(session), event));
        ctx.emit('session/event', session, event);   // 真总线投递（session, event）双参
        return event;
      },
    };
    const agent = {
      id: `agent-${label}`, session, followups: [], cancels: [],
      followup(m) { agent.followups.push(m); },
      cancel(a, b) { agent.cancels.push([a, b]); },
    };
    session.agentRef = agent;
    byId.set(agent.id, agent);
    byId.set(session.id, agent);
    return agent;
  };
  // L4 用：保留原始事件（含历史时间戳）折叠 + 真总线投递；_seed 直接写入前缀折叠态
  const _raw = (session, event) => {
    states.set(session, goalDef.apply(ctx.sessionProjections.stateOf(session), event));
    ctx.emit('session/event', session, event);
  };
  const _seed = (session, st) => { states.set(session, st); };
  return { ctx, goals, mkAgent, _raw, _seed };
}

/* ============================== L1：真 dsh-goal 语义 ============================== */

// 1) revision 链 + activation 真实语义 + 2) 真实错误码
{
  const { goals, mkAgent } = makeWorld();
  const agent = mkAgent('l1-chain');
  const v1 = goals.create(agent, { objective: 'L1 链式验证' });
  const g1 = goals.get(agent);
  const okCreate = v1.revision === 1 && g1.phase === 'active' && g1.activation === 'armed';
  const v2 = goals.pause(agent, { id: v1.id, revision: 1 });
  const g2 = goals.get(agent);
  const okPause = v2.revision === 2 && g2.phase === 'paused' && g2.activation === 'disarmed';
  let staleCode = '';
  try { goals.resume(agent, { id: v1.id, revision: 1 }); } catch (e) { staleCode = e.code; }
  const v3 = goals.resume(agent, { id: v1.id, revision: 2 });
  const g3 = goals.get(agent);
  const okResume = v3.revision === 3 && g3.phase === 'active' && g3.activation === 'armed';
  let dupCode = '';
  try { goals.resume(agent, { id: v1.id, revision: 3 }); } catch (e) { dupCode = e.code; }
  case_(okCreate && okPause && okResume && staleCode === 'GOAL_STALE_REVISION' && dupCode === 'GOAL_INVALID_TRANSITION',
    'L1 真服务链：create/pause/resume revision 1→2→3、activation armed↔disarmed；stale ref 与重复 resume 抛真实错误码',
    JSON.stringify({ okCreate, okPause, okResume, staleCode, dupCode }));
}

// 3) 预算守卫：真 user/message 回合事件把 roundsStarted 折到顶 ⇒ resume 抛 GOAL_INVALID_TRANSITION
{
  const { goals, mkAgent } = makeWorld();
  const agent = mkAgent('l1-budget');
  const v1 = goals.create(agent, { objective: 'L1 预算验证', maxGoalRounds: 2 });
  agent.session.append('user/message', { source: { kind: 'goal', goalId: v1.id, revision: 1, round: 1 }, content: [] });
  agent.session.append('user/message', { source: { kind: 'goal', goalId: v1.id, revision: 1, round: 2 }, content: [] });
  const rounds = goals.get(agent).roundsStarted;
  goals.pause(agent, { id: v1.id, revision: 1 });
  let code = '', msg = '';
  try { goals.resume(agent, { id: v1.id, revision: 2 }); } catch (e) { code = e.code; msg = e.message; }
  case_(rounds === 2 && code === 'GOAL_INVALID_TRANSITION' && /exhausted/.test(msg),
    'L1 预算守卫：roundsStarted 折到 maxGoalRounds(2) 后 resume 被真服务拒绝（插件 budgetOk 预检对应的真实兜底）',
    `rounds=${rounds} code=${code} msg=${msg.slice(0, 70)}`);
}

// 4) R+1 硬不变量：跳号 goal/change ⇒ 真 fold 置 failure ⇒ get 抛「goal replay failed」
{
  const { goals, mkAgent } = makeWorld();
  const agent = mkAgent('l1-invariant');
  const v1 = goals.create(agent, { objective: 'L1 不变量验证' });
  agent.session.append('goal/change', {   // 唯一违规点：revision 3 跳过了 2
    kind: 'goal/change', version: 1, operation: 'pause',
    goal: { id: v1.id, revision: 3, objective: v1.objective, phase: 'paused', maxGoalRounds: v1.maxGoalRounds },
    roundsStarted: 0, createdAt: v1.createdAt, updatedAt: Date.now(),
  });
  let msg = '';
  try { goals.get(agent); } catch (e) { msg = e.message; }
  case_(/goal replay failed/.test(msg) && /advance the current goal by one revision/.test(msg),
    'L1 R+1 硬不变量：revision 跳号被真 fold 拒绝（rearm「恰=快照+1」条件的地基不是假设）',
    msg.slice(0, 110));
}

/* ====================== L2：真 cordis 装配 + 全链路对销 ====================== */

async function wirePlugin(world, cfg) {
  const captured = { pluginCtx: null };
  world.ctx.plugin({
    name: mod.name, inject: mod.inject,
    apply: (c, ccfg) => { captured.pluginCtx = c; return mod.apply(c, ccfg); },
  }, cfg);
  await tick(50);   // cordis 4 的 plugin apply 异步落地（实测）：等它注册完再喂事件
  return captured;
}

// 事件传播已实测：root.emit 能到插件子上下文、插件子上下文 emit 冒泡到 root（GoalService）。
// 事件须带历史时间戳（成熟窗口/S1 跨度都读 event.time）⇒ L2 各案用内联 put() 构造事件，
// 走与 session.append 相同的「过真 projection + 真总线投递」路径。

// 6) 主路径 + 5) inject 真实解析
{
  const world = makeWorld();
  const { goals, mkAgent, ctx } = world;
  const agent = mkAgent('l2-main');
  const captured = await wirePlugin(world, { enabled: true, dryRun: false, denyToolsMinutes: 0.002, log: '/tmp/lr-int-l2a.log', notifySession: '' });

  const v1 = goals.create(agent, { objective: 'L2 主路径' });
  // cordis 子上下文取服务可能过代理 ⇒ 不用 === 身份，用**功能同一性**：
  // 经插件上下文读到 root 侧刚建的 goal 视图，证明解析落到同一个真服务。
  let viaPlugin;
  try { viaPlugin = captured.pluginCtx.goals.get(agent); } catch (e) { viaPlugin = `ERR:${e.message}`; }
  case_(!!(viaPlugin && viaPlugin.id === v1.id && viaPlugin.revision === 1 && viaPlugin.activation === 'armed')
    && typeof captured.pluginCtx.agents.get === 'function',
    'L2 inject 真实解析：插件上下文经 ctx.goals 读到 root 侧所建 goal 的真视图（功能同一性）；ctx.agents 可达',
    `viaPlugin=${JSON.stringify(viaPlugin)}`);
  // 带历史时间戳的事件经真 append 同路径投递：手动构造 event 走 session.append 的等价内部步骤
  const BASE = Date.now() - 30 * 60 * 1000;
  const put = (type, data, i, dt = 0) => {
    const event = { type, seq: agent.session.seq, time: BASE + i * 40000 + dt, data };
    agent.session.seq += 1;
    ctx.emit('session/event', agent.session, event);
  };
  put('turn/start', { turn: 1 }, 0);
  for (let i = 0; i < 12; i += 1) {
    put('tool/call', { turn: 1, name: 'bash', arguments: JSON.stringify({ command: 'tail -1 /tmp/job.log' }) }, i);
    put('tool/result', { turn: 1, message: { content: [{ type: 'text', text: 'waiting' }] } }, i, 5000);
  }
  put('assistant/message', { turn: 1, message: { content: [] } }, 12);
  await tick();   // recover 腿（defer 出发布周期）：快照 rev1 + cancel(hook) + 注入

  const cancelOk = agent.cancels.length === 1 && agent.cancels[0][0].kind === 'hook'
    && String(agent.cancels[0][0].reason || '').includes('loop-recovery/');
  goals.pause(agent, { id: v1.id, revision: 1 });   // 模拟 goal-round-driver 联动腿（真服务调用）
  await tick(400);   // 禁窗 120ms 到期 ⇒ rearm 对销腿
  const fin = goals.get(agent);
  case_(cancelOk && fin.revision === 3 && fin.phase === 'active' && fin.activation === 'armed'
    && agent.followups.length === 1,
    'L2 全链路主路径：真总线定罪 ⇒ cancel(hook) ⇒ 真 pause ⇒ 到期插件调真 resume ⇒ 终态 rev3 active+armed，无兜底消息',
    `cancels=${agent.cancels.length} fin=${JSON.stringify({ rev: fin.revision, phase: fin.phase, act: fin.activation })} followups=${agent.followups.length}`);
}

// 7) 防顶撞（真语义版）：cancel 后真服务 revision 连走三步 ⇒ 插件不对销、发兜底、goal 保持 paused
{
  const world = makeWorld();
  const { goals, mkAgent, ctx } = world;
  const agent = mkAgent('l2-tamper');
  await wirePlugin(world, { enabled: true, dryRun: false, denyToolsMinutes: 0.002, log: '/tmp/lr-int-l2b.log', notifySession: '' });
  const v1 = goals.create(agent, { objective: 'L2 防顶撞' });
  const BASE = Date.now() - 30 * 60 * 1000;
  const put = (type, data, i, dt = 0) => {
    const event = { type, seq: agent.session.seq, time: BASE + i * 40000 + dt, data };
    agent.session.seq += 1;
    ctx.emit('session/event', agent.session, event);
  };
  put('turn/start', { turn: 1 }, 0);
  for (let i = 0; i < 12; i += 1) {
    put('tool/call', { turn: 1, name: 'bash', arguments: JSON.stringify({ command: 'tail -1 /tmp/job.log' }) }, i);
    put('tool/result', { turn: 1, message: { content: [{ type: 'text', text: 'waiting' }] } }, i, 5000);
  }
  put('assistant/message', { turn: 1, message: { content: [] } }, 12);
  await tick();   // 快照 {rev1} + cancel
  goals.pause(agent, { id: v1.id, revision: 1 });      // 驱动器联动：rev1→2
  goals.resume(agent, { id: v1.id, revision: 2 });     // 总裁/模型期间动手：rev2→3
  goals.pause(agent, { id: v1.id, revision: 3 });      // 又停下：rev3→4
  await tick(400);
  const fin = goals.get(agent);
  case_(fin.revision === 4 && fin.phase === 'paused' && agent.followups.length === 2,
    'L2 防顶撞（真语义）：快照后 revision 走出 +3 ⇒ 插件不 resume、发兜底，goal 保持 paused（rev4）',
    `fin=${JSON.stringify({ rev: fin.revision, phase: fin.phase })} followups=${agent.followups.length}`);
}

/* ============================== L3：真日志回放 ============================== */
// 全量解析一次（L4 精确前缀折叠复用）；L3 用过滤子集控制体量
const ALL_EVENTS = [];
let SID = '';
{
  const raw = execFileSync('zstd', ['-dc', QWFN_LOG], { maxBuffer: 512 * 1024 * 1024 }).toString('utf8');
  for (const line of raw.split('\n')) {
    if (!line) continue;
    let e;
    try { e = JSON.parse(line); } catch { continue; }
    if (e.type === 'session' && e.id) { SID = e.id; continue; }
    if (typeof e.seq === 'number') ALL_EVENTS.push(e);
  }
}
const QWFN_EVENTS = ALL_EVENTS.filter((e) => {
  const t = e.data && e.data.turn;
  return (typeof t === 'number') ? (t <= 8 || (t >= 700 && t <= 707) || t >= 844) : true;
});
{
  const sid = SID;
  const events = QWFN_EVENTS;

  // 单元测试式 harness（L3 测真实事件形状/体量过插件逻辑；真总线投递已被 L2 证明）
  const calls = { cancel: [], followup: [] };
  const handlers = { session: null };
  const ctx = {
    logger: () => ({ info: () => {}, warn: () => {} }),
    on: (k, f) => { if (k === 'session/event') handlers.session = f; },
    agents: { get: () => ({ followup: (m) => calls.followup.push(m), cancel: (a, b) => calls.cancel.push([a, b]) }) },
  };
  const LOGF = '/tmp/lr-int-replay.log';
  try { fs.unlinkSync(LOGF); } catch {}
  mod.apply(ctx, { enabled: true, dryRun: false, denyToolsMinutes: 0.002, log: LOGF, notifySession: '' });

  const t0 = Date.now();
  let feedErr = '';
  try {
    for (const e of events) handlers.session({ id: sid }, e);
  } catch (error) { feedErr = error && error.message; }
  await tick(600);
  const log = fs.existsSync(LOGF) ? fs.readFileSync(LOGF, 'utf8') : '';
  const convicted = [...log.matchAll(/turn=(\d+) 判为循环 ([A-Z0-9,]+)/g)]
    .map((m) => ({ turn: Number(m[1]), signals: m[2] }));
  const turns = new Set(convicted.map((c) => c.turn));
  console.log(`  … L3 回放：${events.length} 事件 / ${((Date.now() - t0) / 1000).toFixed(1)}s / 定罪 ${JSON.stringify(convicted)}`);

  const must = [960, 966, 973, 982, 985];
  case_(!feedErr, 'L3 回放全程插件不抛异常（真实事件形状：reasoning/tool-call 块、巨型结果文本）', feedErr);
  case_(must.every((t) => turns.has(t)),
    'L3 复现今天五次真实定罪（线上 loop-recovery.log 为证）：turns 960 / 966 / 973 / 982 / 985',
    `命中=${must.filter((t) => turns.has(t))} 全量=${[...turns].sort((a, b) => a - b)}`);
  const fp = [...turns].filter((t) => t <= 8 || (t >= 700 && t <= 707));
  case_(fp.length === 0,
    'L3 健康控制段零误报：turns 1-8 与 700-707（约 2000+ 真实事件）无一定罪',
    `误报=${JSON.stringify(fp)}`);
  // 定罪上界动态取真：allowed = 线上 loop-recovery.log 中本会话的全部已定罪轮
  // ∪ S6 复读持续窗 863-874（窗口内 629 字复读体 4 次的证据持续期，每轮各判一次属
  // 设计语义；865/866/869-873 的 362 字巡检报告归一化后互不相同，已实测非误报）。
  // 会话若继续空转、线上继续定罪，allowed 自动随线上记录增长，不用追着改测试。
  const liveLog = fs.readFileSync('/home/cx/dptest/reports/loop-recovery.log', 'utf8');
  const allowed = new Set([...liveLog.matchAll(new RegExp(`sid=${sid} turn=(\\d+) 判为循环`, 'g'))]
    .map((m) => Number(m[1])));
  for (let t = 863; t <= 874; t += 1) allowed.add(t);
  const extra = [...turns].filter((t) => !allowed.has(t));
  // cancel=3 而非 ≥4：回放把全部定罪压缩在真实时间的几秒内，断路器 10 分钟 3 次正确限流
  //（限流行为本身已被单元测试用例 4 钉死）；此处只验证断路器按预期触发且未失控。
  case_(extra.length === 0 && calls.cancel.length === 3,
    'L3 定罪闭合：全部定罪 ∈ 线上实时记录 ∪ S6 持续窗(863-874)；断路器限流 cancel=3',
    `越界=${JSON.stringify(extra)} cancel=${calls.cancel.length} allowed=${[...allowed].sort((a, b) => a - b)}`);
}

/* ============ L4：真日志 × 真 dsh-goal 的 rearm 对销（QWFN1010 现场） ============ */

// 11)+12) L4a 正路径：turn 973 真实现场。精确折叠 970 前前缀（goal rev14 active+armed，
//   rounds 561/1024）→ 喂 970-973 真事件（S5 定罪、插件快照真视图、mock cancel 仅记录）
//   → 喂真 pause(rev15) → 禁窗到期插件对真服务 resume ⇒ rev16 active+armed ——
//   自动复现总裁 16:20 的人工 resume（真日志 seq 51424），且不发兜底消息。
//   注：rev14/15/16 是真日志锚定值（append-only 历史，稳定）；编排用 windowCallsMin:999
//   关掉 W1（截断流下 973 是唯一已完成空转轮，W1 会重复定罪干扰计数），只留 S5 单轮判据。
{
  const world = makeWorld();
  const { goals, mkAgent, _raw, _seed } = world;
  const agent = mkAgent('l4a');
  const cut = ALL_EVENTS.find((e) => e.data && e.data.turn === 970);
  let pre = goalDef.init();
  for (const e of ALL_EVENTS) { if (e.seq < cut.seq) pre = goalDef.apply(pre, e); else break; }
  _seed(agent.session, pre);
  const resumeCalls = [];
  const origResume = goals.resume.bind(goals);
  goals.resume = (a, ref) => { resumeCalls.push(ref); return origResume(a, ref); };
  const LOGF = '/tmp/lr-int-l4a.log';
  try { fs.unlinkSync(LOGF); } catch {}
  await wirePlugin(world, { enabled: true, dryRun: false, denyToolsMinutes: 0.02,
    windowCallsMin: 999, log: LOGF, notifySession: '' });

  const te973 = ALL_EVENTS.find((e) => e.type === 'turn/end' && e.data && e.data.turn === 973);
  const pauseEv = ALL_EVENTS.find((e) => e.type === 'goal/change' && e.seq > te973.seq);
  const first973 = ALL_EVENTS.find((e) => e.data && e.data.turn === 973).seq;
  const streamA = ALL_EVENTS.filter((e) => e.seq >= cut.seq && e.seq <= pauseEv.seq
    && (!(typeof (e.data && e.data.turn) === 'number') || e.data.turn >= 970));
  for (const e of streamA) {
    _raw(agent.session, e);
    if (e.seq >= first973) await tick(0);   // 定罪段逐事件让步：defer 腿（快照+cancel）及时跑
  }
  const pauseView = goals.get(agent);
  case_(pauseView.phase === 'paused' && pauseView.activation === 'disarmed'
    && agent.cancels.length === 1 && agent.cancels[0][0].kind === 'hook',
    'L4a 现场核对：真事件流定罪 turn973 ⇒ cancel(hook)×1；真 pause 落盘为 paused/disarmed',
    `pause=${JSON.stringify({ rev: pauseView.revision, phase: pauseView.phase, rounds: pauseView.roundsStarted })} cancels=${agent.cancels.length}`);
  await tick(1600);   // 禁窗 0.02min=1.2s 到期 ⇒ rearm 对销腿
  const fin = goals.get(agent);
  const log = fs.existsSync(LOGF) ? fs.readFileSync(LOGF, 'utf8') : '';
  case_(resumeCalls.length === 1 && resumeCalls[0].revision === pauseView.revision
    && fin.revision === pauseView.revision + 1 && fin.phase === 'active' && fin.activation === 'armed'
    && agent.followups.length === 1 && log.includes('已自动 rearm'),
    'L4a 正路径对销：快照(rev14)→真 pause(rev15)→插件调真 resume ⇒ rev16 active+armed，'
    + '无兜底消息——自动复现总裁 16:20 的人工 resume（真日志 seq 51424）',
    `resume=${JSON.stringify(resumeCalls)} fin=${JSON.stringify({ rev: fin.revision, phase: fin.phase, act: fin.activation })} followups=${agent.followups.length} budget=${pauseView.roundsStarted}/${pauseView.maxGoalRounds}`);
}

// 13) L4b 反路径：全量真实流（含总裁 16:20 真 resume rev16/17、982 真 pause rev18、985 无 pause）
//   同步喂完 ⇒ defer 腿快照落在「事后」终态（paused rev18，非 active+armed）⇒ 插件绝不改写历史：
//   resume spy=0、终态与无插件平行世界逐位一致、只发兜底消息。
{
  const worldA = makeWorld();
  const worldB = makeWorld();
  const agentA = worldA.mkAgent('l4b');
  const agentB = worldB.mkAgent('l4b');
  let resumeSpy = 0;
  const origResume = worldA.goals.resume.bind(worldA.goals);
  worldA.goals.resume = (a, ref) => { resumeSpy += 1; return origResume(a, ref); };
  await wirePlugin(worldA, { enabled: true, dryRun: false, denyToolsMinutes: 0.002,
    log: '/tmp/lr-int-l4b.log', notifySession: '' });
  for (const e of QWFN_EVENTS) { worldA._raw(agentA.session, e); worldB._raw(agentB.session, e); }
  await tick(800);
  const finA = worldA.goals.get(agentA);
  const finB = worldB.goals.get(agentB);
  case_(resumeSpy === 0 && finA.revision === finB.revision && finA.phase === finB.phase
    && finA.activation === finB.activation && agentA.followups.length >= 1,
    'L4b 反路径：全量真实流（含总裁真 resume 与多次真 pause）⇒ 插件不改写历史'
    + '（resume spy=0、终态≡无插件平行世界）、只走兜底',
    `spy=${resumeSpy} A=${JSON.stringify({ rev: finA.revision, phase: finA.phase })} B=${JSON.stringify({ rev: finB.revision, phase: finB.phase })} followups=${agentA.followups.length}`);
}

/* ============================== L5：属性/模糊测试（确定性 PRNG） ============================== */
{
  const mulberry32 = (seed) => () => {
    seed |= 0; seed = (seed + 0x6D2B79F5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  const rnd = mulberry32(20261016);
  const calls = { cancel: 0, followup: 0 };
  const handlers = { session: null };
  const fctx = {
    logger: () => ({ info: () => {}, warn: () => {} }),
    on: (k, f) => { if (k === 'session/event') handlers.session = f; },
    agents: { get: () => ({ followup: () => { calls.followup += 1; }, cancel: () => { calls.cancel += 1; } }) },
  };
  mod.apply(fctx, { enabled: true, dryRun: false, log: '/tmp/lr-int-fuzz.log', notifySession: '' });
  const tools3 = ['bash', 'grep', 'read'];

  // 14) L5a 健康属性：200 条随机流（参数互异、结果互异）⇒ 零定罪；垃圾形状事件 ⇒ 零抛出
  let threw = '';
  try {
    for (let s = 0; s < 200; s += 1) {
      const session = { id: `sid-fuzz-ok-${s}` };
      const base = 1700000000000 + s * 3600000;
      const nCall = 8 + Math.floor(rnd() * 12);
      handlers.session(session, { type: 'turn/start', time: base, data: { turn: 1 } });
      for (let i = 0; i < nCall; i += 1) {
        const t = base + i * (30000 + Math.floor(rnd() * 30000));
        handlers.session(session, { type: 'tool/call', time: t, data: { turn: 1, name: tools3[Math.floor(rnd() * 3)], arguments: JSON.stringify({ c: `probe-${s}-${i}` }) } });
        handlers.session(session, { type: 'tool/result', time: t + 1000, data: { turn: 1, message: { content: [{ type: 'text', text: `out-${s}-${i}-${rnd()}` }] } } });
      }
      handlers.session(session, { type: 'assistant/message', time: base + 900000, data: { turn: 1, message: { content: [{ type: 'text', text: `结论 ${s}` }] } } });
      handlers.session(session, { type: 'turn/end', time: base + 900100, data: { turn: 1, reason: { kind: 'completed' } } });
      // 垃圾形状事件（缺 data / data:null / message:null / content 非数组 / arguments 非字符串 / NaN 时间）
      handlers.session(session, { type: 'tool/result' });
      handlers.session(session, { type: 'tool/call', data: null });
      handlers.session(session, { type: 'assistant/message', data: { turn: 2, message: null } });
      handlers.session(session, { type: 'tool/result', time: NaN, data: { turn: 2, message: { content: 'not-an-array' } } });
      handlers.session(session, { type: 'tool/call', time: base, data: { turn: 2, name: undefined, arguments: 123 } });
    }
  } catch (error) { threw = error && error.message; }
  await tick(50);
  case_(!threw && calls.cancel === 0 && calls.followup === 0,
    'L5a 健康属性：200 条随机健康流零定罪、垃圾形状事件零抛出',
    `threw=${threw} cancel=${calls.cancel} followup=${calls.followup}`);

  // 15) L5b 漏报属性：50 条归一化等价复读流（ISO 时间戳/≥8位hex/小数噪声全被 VOLATILE 抹平
  //     ⇒ digest 相同）⇒ 100% 定罪（S5：同动作 ≥10 + 零正文 + 过成熟窗）
  let missed = 0;
  for (let s = 0; s < 50; s += 1) {
    const session = { id: `sid-fuzz-loop-${s}` };
    const base = 1700000000000 + (s + 1000) * 3600000;
    const before = calls.cancel;
    handlers.session(session, { type: 'turn/start', time: base, data: { turn: 1 } });
    for (let i = 0; i < 12; i += 1) {
      const t = base + i * (30000 + Math.floor(rnd() * 30000));
      handlers.session(session, { type: 'tool/call', time: t, data: { turn: 1, name: 'bash', arguments: JSON.stringify({ command: `tail -1 /var/log/job-${s}.log` }) } });
      handlers.session(session, { type: 'tool/result', time: t + 1000, data: { turn: 1, message: { content: [{ type: 'text', text: `waiting 2026-10-16T1${i % 10}:0${i % 6}:00Z facedead${i}12345 3.14${i}` }] } } });
    }
    handlers.session(session, { type: 'assistant/message', time: base + 720000, data: { turn: 1, message: { content: [] } } });
    await tick(5);   // recover 腿 setTimeout(0)
    if (calls.cancel === before) missed += 1;
  }
  case_(missed === 0, 'L5b 漏报属性：50 条归一化等价复读流 100% 定罪（随机噪声被归一化抹平）',
    `missed=${missed}/50`);
}

let bad = 0;
for (const [ok, title, detail] of results) {
  if (!ok) bad += 1;
  console.log(`  ${ok ? '✅' : '✗ '} ${title}${ok ? '' : `   [${detail}]`}`);
}
console.log(`\n  ${results.length - bad}/${results.length} 项通过`);
process.exit(bad ? 1 : 0);
