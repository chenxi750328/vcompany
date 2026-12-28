/**
 * loop-recovery —— 空转/退化循环的判定与**自动恢复**（2026-10-14 第2版）
 *
 * 判定层与 `tools/loop-detector.py` **同口径**（该版本经独立复核席盲测：FP 0/598、FN 0/3）：
 *   S1 同动作同结果重复：同一「工具+归一化参数」的返回摘要相同 ≥repeatTimes(9) 次，
 *      **且占该轮调用 ≥dominantShare(0.3)**（在线安全：不依赖"正文还没写出来"这一瞬时状态），
 *      **且**跨度 ≥repeatSpanMinutes(5) 分钟
 *   S3 结果新颖度塌陷：**非空**结果的 distinct/总数 ≤noveltyFloor(0.2)，非空 ≥minNonEmpty(15)，
 *      且重复占主导 ≥dominantMin(5)
 *   S5 同动作重复（不看结果是否相同）≥sameActionTimes(10) 且整轮正文 0 字
 *   W1 跨轮窗口：最近 windowTurns(12) 轮累计正文 0 字、累计调用 ≥windowCallsMin(12)，且窗口内有重复证据
 *   结果摘要先归一化（去时间戳/hex/小数；**不抹裸整数** —— 会抹掉 item/value 等合法区分信息）
 *
 * 在线安全（复核席条件 #5/#6）：
 *   · **配对护栏**：配对率 < pairedFloor(0.8) ⇒ 不判定（结果尚未落盘，轮进行中）
 *   · **成熟窗口**：首调用起 < matureSeconds(120) 秒内不判定（避免刚起步就动手）
 *   · 默认 `enabled:false` + `dryRun:true`：**只记录，不动作**
 *
 * 恢复动作（仅在 enabled=true 且 dryRun=false 时执行，须总裁批准）：
 *   ① agent.cancel({kind:'hook',reason:'loop-recovery/idle-spin'},{keepInbox:true})
 *      —— 2026-10-16 起由 'user' 改 'hook'（总裁批：停/恢对称；turn/end 落 aborted{hook:...}，
 *         审计可区分总裁停止 vs 看门狗停止；一方先例 dsh-deepseek-account）
 *   ② 注入"≤5 行给结论、本轮禁工具"（会话内告知；不承担恢复职责——实测本地模型只回 "**"）
 *      —— 动作腿一律 defer 出 session/event 发布周期（append 重入保护），cancel 先于注入，失败退避重试
 *   ③ tools/pre-execute 在 denyToolsMinutes 内 deny（默认只禁 bash；主导占比 ≥0.8 时收窄到主导工具）
 *      —— 注意：**不要按注释实现**，以 DEFAULTS 与代码为准（此前注释曾漂移）
 *   ④ 断路器：10 分钟 ≥3 次即停自动恢复、只告警；CS-SDK/CS-CLI/CS-BRG 席位豁免（excludeSessions）
 *   ⑤ 台账 + 通报。**不把 compact 当恢复手段**（实测压缩后仍继续空转 76 次）。
 *   ⑥ 禁窗到期腿 goal rearm 对销（2026-10-16 总裁批，评审件
 *      reports/loop-recovery-恢复对称性修复-评审件_V1.md）：cancel 前快照 ctx.goals.get
 *      （仅 active+armed 才记）；禁窗到期复核「同 id、paused、revision 恰=快照+1、预算未耗尽」
 *      ⇒ ctx.goals.resume(ref 用当前 revision)——谁污染谁治理：只撤销自己 cancel 触发的
 *      驱动器联动 pause（dsh-goal-round-driver 对任何 aborted 都 pause，revision 每 transition
 *      恰 +1 是 dsh-goal 硬不变量，故 revision+1 比对=中间只有本次 pause=防顶撞总裁的门）。
 *      不监听 goal/change、不读 goal 内容。条件不符/抛错/goals 服务缺失 ⇒ 全 catch 降级
 *      发兜底驱动消息（"继续你被打断的工作"，文案零内部机制词）。
 */
import fs from 'node:fs';
import { createUserMessage } from '@deepseek-ai/dsh-llm';

const name = 'loop-recovery';
// 0.2 契约：ctx.<service> 必须先模块级声明，否则 cordis 抛 "cannot get property ... without inject"。
// 2026-10-15 13:31 线上实锤：inject=[] ⇒ act() 访问 ctx.agents 被拒 ⇒ cancel/注入腿失败、只有 deny 腿生效。
// 2026-10-16：+ 'goals'（恢复对称性修复⑥：cancel 前快照 + 禁窗到期 resume 对销；
//   服务缺失时该腿整体降级兜底、不影响其余功能——goal-round-driver 一方插件同此前例）
const inject = ['agents', 'goals'];

const DEFAULTS = {
  enabled: false,
  dryRun: true,
  repeatTimes: 9,
  dominantShare: 0.3,
  repeatSpanMinutes: 5,
  noveltyFloor: 0.2,      // C1：0.3→0.2（消除 DP 轮722 边界伪触发）
  minNonEmpty: 15,       // C1：10→15
  dominantMin: 5,
  sameActionTimes: 10,
  pairedFloor: 0.8,
  // H2 自指涉门控：**默认关**（总裁未裁：复核席实测"开了代价为零"，CS-SDK 主张"默认 False 等总裁裁"）
  selfRefOnly: false,
  ownSessionId: '',
  matureSeconds: 120,     // C1：成熟窗口 60→120 秒
  windowTurns: 12,       // H3：N2「每轮 1 次连刷 40 轮」的最小充分窗口
  windowCallsMin: 12,
  windowSameActionMin: 10,
  windowNoveltyFloor: 0.2,
  // S6「正文复读」（2026-10-15 总裁批「加」）：补 S5/W1 的盲区 —— 它们都要求整轮正文=0，
  // 而 QWFN1010 的循环每轮都吐一段**字节相同**的正文（本例 629 字），正好钻过零正文门槛。
  // S6 判据：最近 windowTurns 个**已完成轮**里，同一段「长正文指纹」出现 ≥bodyRepeatTurns 次（**不要求连续**，
  // 容忍定时巡检等异形轮穿插），且参与计数的轮须正文够长(≥bodyRepeatMinLen 归一化字符)+带 ≥1 次工具调用。
  // FP 护栏：长度门槛挡掉「完成/已提交」等短确认；工具护栏排除纯对话；只认已完成轮。
  // 离线实测（QWFN1010 全 868 轮）：命中循环轮 863~868、全程 0 误报。
  bodyRepeatTurns: 4,
  bodyRepeatMinLen: 120,
  maxRecoveriesPer10min: 3,
  denyToolsMinutes: 3,
  recoverRetries: 5,     // 恢复动作腿（cancel/注入）失败时的退避重试次数
  recoverRetryMs: 500,   // 重试基准间隔（第 n 次等 n×该值）
  // C15（复核席量化建议）：默认只禁 bash —— 7 个真失控的肇事工具全是 bash（覆盖 7/7），
  // 同时保留 read/grep/edit/subagent 等取证能力；合法重型轮仅被砍 4~49%。
  // 留空数组 = 全域禁（**不推荐**：复核席实测对 541/542 这类主导占比 1%/0% 的形态全域禁也无效，
  // 反而打聋正常查证）。主导组占比 ≥0.8 时再收窄到该组工具。
  denyOnlyTools: ['bash'],
  // 名单制（总裁 2026-10-15 裁：include-list 而非豁免制）——非空时只闸名册内会话。
  // 名册 = QWFN/strata 分身（config/agnet/clones.json）；CS 三席永不进名册。
  includeSessions: [],
  // CS-SDK 要求（§10）：不要对 CS-SDK / CS-CLI / CS-BRG 开恢复（它们是长任务取证席位）。
  // 匹配规则：会话 id 前缀命中即豁免（此处放三个席位的会话 id 前缀）。
  excludeSessions: ['session-a8d9c16f', 'session-b1179c64', 'session-222b6a9c'],
  narrowDenyToDominant: true,
  denyDominantShare: 0.8,
  notifySession: '',
  log: '/home/cx/dptest/reports/loop-recovery.log',
};

const SESSIONS = new Map();
const cache = new Map();

function logTo(cfg, line) {
  try { fs.appendFileSync(cfg.log || DEFAULTS.log, `${new Date().toISOString()} ${line}\n`); } catch { /* ignore */ }
}

function notify(cfg, text) {
  const sid = String(cfg.notifySession || '').trim();
  if (!sid) return;
  try {
    const dir = '/home/cx/.dsh-02/storages/session-mail';
    fs.mkdirSync(dir, { recursive: true });
    fs.appendFileSync(`${dir}/${sid}.jsonl`, JSON.stringify({
      id: `${Date.now()}-${Math.random().toString(16).slice(2, 10)}`,
      from: 'loop-recovery', to: sid, text, ts: new Date().toISOString(), tag: 'loop-recovery',
    }) + '\n');
  } catch (error) { logTo(cfg, `notify failed: ${error && error.message}`); }
}

const VOLATILE = [
  [/\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(\.\d+)?Z?/g, '<ts>'],
  [/\b[0-9a-fA-F]{8,}\b/g, '<hex>'],
  [/\d+\.\d+/g, '<f>'],
];

function normalizeResult(text) {
  let out = String(text || '');
  for (const [rx, rep] of VOLATILE) out = out.replace(rx, rep);
  return out.replace(/\s+/g, ' ').trim();
}

function digest(text) {
  const s = normalizeResult(text);
  let h = 2166136261;
  for (let i = 0; i < s.length; i += 1) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); }
  return `${s.length}:${(h >>> 0).toString(16)}`;
}

function normArgs(raw) {
  let v = raw;
  try { v = JSON.stringify(JSON.parse(raw)); } catch { /* keep raw */ }
  return String(v || '').replace(/\s+/g, ' ').trim();
}

/** 事件 → 轮级指标（与 Python `turn_metrics` 同口径）。 */
export function metricsFromEvents(events) {
  const per = new Map();
  const slot = (turn) => {
    if (!per.has(turn)) per.set(turn, { calls: [], textLen: 0, bodyText: '', firstTs: null, lastTs: null });
    return per.get(turn);
  };
  for (const e of events) {
    const d = (e && e.data) || {};
    const turn = d.turn;
    if (turn === undefined || turn === null) continue;
    const s = slot(turn);
    const ts = e.time || 0;
    if (s.firstTs === null || ts < s.firstTs) s.firstTs = ts;
    if (s.lastTs === null || ts > s.lastTs) s.lastTs = ts;
    if (e.type === 'tool/call') {
      s.calls.push({ name: d.name, args: normArgs(d.arguments), digest: null });
    } else if (e.type === 'tool/result') {
      const msg = d.message || {};
      const txt = (msg.content || []).filter((b) => b && b.type === 'text').map((b) => b.text || '').join('');
      const target = s.calls.find((c) => c.digest === null);
      if (target) { target.digest = digest(txt); target.empty = !txt.trim(); }
    } else if (e.type === 'assistant/message') {
      const msg = d.message || {};
      const bodyChunk = (msg.content || []).filter((b) => b && b.type === 'text')
        .map((b) => b.text || '').join('');
      s.textLen += bodyChunk.length;
      if (bodyChunk) s.bodyText += bodyChunk;   // S6：累计本轮助手正文，用于跨轮「正文复读」指纹
    }
  }
  return per;
}

/** 单轮判定（与 Python `judge` 同口径）。 */
export function judgeTurn(m, cfgIn) {
  const cfg = { ...DEFAULTS, ...(cfgIn || {}) };
  const calls = (m && m.calls) || [];
  const n = calls.length;
  if (!n) return { loop: false, signals: [], detail: { calls: 0 } };
  const paired = calls.filter((c) => c.digest);
  const pairedRatio = paired.length / n;
  if (pairedRatio < cfg.pairedFloor) {
    return { loop: false, signals: [], detail: { calls: n, pairedRatio: Number(pairedRatio.toFixed(3)),
      skipped: '未配对结果过多（轮仍在进行中）⇒ 不判定' } };
  }
  const groups = new Map();
  for (const c of calls) {
    const k = `${c.name}\u0000${c.args}`;
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(c.digest);
  }
  let worstN = 0;
  let sameAction = 0;
  let worstKey = null;
  for (const [k, ds] of groups) {
    if (ds.length > sameAction) worstKey = k;
    sameAction = Math.max(sameAction, ds.length);
    const cnt = new Map();
    for (const d of ds) if (d) cnt.set(d, (cnt.get(d) || 0) + 1);
    for (const [, v] of cnt) worstN = Math.max(worstN, v);
  }
  const nonempty = paired.filter((c) => !c.empty);
  const distinct = new Set(nonempty.map((c) => c.digest)).size;
  const novelty = nonempty.length ? distinct / nonempty.length : 0;
  const cntNE = new Map();
  for (const c of nonempty) cntNE.set(c.digest, (cntNE.get(c.digest) || 0) + 1);
  const dominant = cntNE.size ? Math.max(...cntNE.values()) : 0;
  const spanMin = (m.firstTs && m.lastTs) ? (m.lastTs - m.firstTs) / 60000 : 0;
  const signals = [];
  // S1（在线安全版）：同结果重复 ≥repeatTimes **且占该轮 ≥dominantShare** **且跨度够长**
  if (worstN >= cfg.repeatTimes && worstN / n >= cfg.dominantShare && spanMin >= cfg.repeatSpanMinutes) {
    signals.push('S1');
  }
  if (nonempty.length >= cfg.minNonEmpty && novelty <= cfg.noveltyFloor && dominant >= cfg.dominantMin) {
    signals.push('S3');
  }
  // C16 自指涉门控（CS-SDK 口径：本会话 id ∧ 本会话日志路径；不是"或"）
  let selfRefOk = true;
  if (cfg.selfRefOnly && String(cfg.ownSessionId || '').trim()) {
    // CS-SDK 规格：必须**同时** ① 含**完整**本会话 id ② 含 session.v4.jsonl（可带 .zstd）
    // 或路径段 .../sessions/**/<完整 id>/ ；排除裸 .jsonl/.log/sessions/ 与 /tmp/<sid>*.jsonl
    const domArgs = worstKey ? String(worstKey).split('\u0000')[1] || '' : '';
    const raw = String(cfg.ownSessionId).trim();
    const full = raw.startsWith('session-') ? raw : `session-${raw}`;
    const hasId = domArgs.includes(full);
    const hasJsonl = domArgs.includes('session.v4.jsonl');
    const hasSeg = new RegExp(`/sessions/[^ ]*/${full.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}/`).test(domArgs);
    selfRefOk = hasId && (hasJsonl || hasSeg);
  }
  if (sameAction >= cfg.sameActionTimes && m.textLen === 0 && selfRefOk) signals.push('S5');
  return { loop: signals.length > 0, signals, detail: {
    calls: n, dominantTool: worstKey ? String(worstKey).split('\u0000')[0] : null,
    paired: paired.length, pairedNonEmpty: nonempty.length,
    pairedRatio: Number(pairedRatio.toFixed(3)), textLen: m.textLen, spanMinutes: Number(spanMin.toFixed(1)),
    novelty: Number(novelty.toFixed(3)), dominantNonEmpty: dominant, sameActionRepeat: sameAction,
    maxIdenticalResultRun: worstN } };
}

/** 跨轮窗口判定（与 Python `judge_window` 同口径）。 */
export function judgeWindow(per, turns, cfgIn) {
  const cfg = { ...DEFAULTS, ...(cfgIn || {}) };
  const win = turns.filter((t) => t !== null && t !== undefined).slice(-cfg.windowTurns);
  const calls = [];
  let text = 0;
  for (const t of win) {
    const s = per.get(t);
    if (!s) continue;
    calls.push(...s.calls);
    text += s.textLen;
  }
  const act = new Map();
  for (const c of calls) {
    const k = `${c.name}\u0000${c.args}`;
    act.set(k, (act.get(k) || 0) + 1);
  }
  // W1 收窄（CS-SDK §11.3）：窗口定罪也要带主导工具/占比，act() 才能把 deny 收窄到肇事工具
  let sameAction = 0;
  let dominantKey = null;
  for (const [k, v] of act) {
    if (v > sameAction) { sameAction = v; dominantKey = k; }
  }
  // C4（复核席 N6）：窗口也要过配对护栏
  const pairedWin = calls.filter((c) => c.digest);
  const pairedRatio = calls.length ? pairedWin.length / calls.length : 0;
  if (calls.length && pairedRatio < cfg.pairedFloor) {
    return { loop: false, signals: [], detail: { windowTurns: win.length, windowCalls: calls.length,
      pairedRatio: Number(pairedRatio.toFixed(3)), skipped: '窗口内未配对结果过多 ⇒ 不判定' } };
  }
  const nonempty = pairedWin.filter((c) => !c.empty);
  const nov = nonempty.length ? new Set(nonempty.map((c) => c.digest)).size / nonempty.length : 1;
  // C14（复核席 R-b 锚定）：被定罪的轮（窗口最后一个已完成轮）自身须零正文且 ≥1 次调用
  const convicted = win.length ? per.get(win[win.length - 1]) : null;
  if (convicted && (convicted.textLen !== 0 || (convicted.calls || []).length < 1)) {
    return { loop: false, signals: [], detail: { windowTurns: win.length, windowCalls: calls.length,
      skipped: 'C14 锚定：被定罪轮自身非零正文或无调用 ⇒ 不判' } };
  }
  const signals = [];
  if (win.length && text === 0 && calls.length >= cfg.windowCallsMin) {
    if (sameAction >= cfg.windowSameActionMin
        || (nonempty.length >= cfg.minNonEmpty && nov <= cfg.windowNoveltyFloor)) signals.push('W1');
  }
  return { loop: signals.length > 0, signals, detail: { windowTurns: win.length, windowCalls: calls.length,
    windowText: text, windowSameAction: sameAction, windowNovelty: Number(nov.toFixed(3)),
    windowPairedRatio: Number(pairedRatio.toFixed(3)),
    calls: calls.length, sameActionRepeat: sameAction,
    dominantTool: dominantKey ? String(dominantKey).split('\u0000')[0] : null } };
}

/** S6 跨轮「正文复读」判定：补 S5/W1 的零正文盲区。
 * 在最近 windowTurns 个**已完成轮**里统计出现最多的「长正文指纹」，≥bodyRepeatTurns 次即判（**不要求连续**，
 * 容忍定时巡检等异形轮穿插）。只有「长正文(≥bodyRepeatMinLen)+带 ≥1 次工具调用」的轮参与计数：
 * 长度护栏挡短确认 FP，工具护栏排除纯对话。归属最后一个已完成轮。 */
export function judgeBody(per, doneTurns, cfgIn) {
  const cfg = { ...DEFAULTS, ...(cfgIn || {}) };
  const need = Math.max(2, Number(cfg.bodyRepeatTurns) || 4);
  const minLen = Number(cfg.bodyRepeatMinLen) || 120;
  const win = (doneTurns || []).filter((t) => t !== null && t !== undefined).slice(-(Number(cfg.windowTurns) || 12));
  const counts = new Map();
  let minBody = Infinity;
  for (const t of win) {
    const s = per.get(t);
    if (!s) continue;
    const body = String(s.bodyText || '');
    const norm = normalizeResult(body);
    if (norm.length >= minLen && (s.calls || []).length >= 1) {
      const dg = digest(body);
      counts.set(dg, (counts.get(dg) || 0) + 1);
      minBody = Math.min(minBody, norm.length);
    }
  }
  if (!counts.size) {
    return { loop: false, signals: [], detail: { bodyWindow: win.length, skipped: '窗口内无「长正文+带工具」轮 ⇒ 不判' } };
  }
  let topDig = null;
  let topN = 0;
  for (const [dg, c] of counts) if (c > topN) { topN = c; topDig = dg; }
  const signals = [];
  if (topN >= need) signals.push('S6');
  return { loop: signals.length > 0, signals, detail: {
    bodyWindow: win.length, bodyRepeatCount: topN, bodyDistinct: counts.size,
    bodyMinLen: minBody === Infinity ? 0 : minBody, bodyDigest: topDig } };
}

function stOf(sid) {
  let s = SESSIONS.get(sid);
  if (!s) { s = { events: [], currentTurn: null, denyUntil: 0, recoveries: [], judged: new Set(), completed: new Set() }; SESSIONS.set(sid, s); }
  return s;
}

function apply(ctx, config = {}) {
  const cfg = { ...DEFAULTS, ...(config || {}) };
  try { ctx.logger('loop-recovery').info(`plugin loaded; enabled=${cfg.enabled} dryRun=${cfg.dryRun}`); } catch { /* ignore */ }
  logTo(cfg, `plugin loaded; enabled=${cfg.enabled} dryRun=${cfg.dryRun}`);

  ctx.on('session/event', (session, event) => {
    try {
      const sid = session && session.id;
      if (!sid || !event) return;
      const s = stOf(sid);
      // C3（复核席发现）：原来在 turn/start 清空事件 ⇒ 在线 judgeWindow 只看得到当前轮，
      // 跨轮保护在生产上等于不存在。改为**保留最近若干轮**（有界缓冲），只更新 currentTurn。
      if (event.type === 'turn/end') {
        // C5：W1 只认已完成轮；C8：轮结束也评估一次（短轮也能被判）
        const tEnd = event.data && event.data.turn;
        if (tEnd !== undefined && tEnd !== null) s.completed.add(tEnd);
        s.events.push(event);
        s.events = s.events.slice(-1500);
        evaluate(cfg, sid, s);
        return;
      }
      if (event.type === 'turn/start') {
        s.currentTurn = (event.data && event.data.turn) ?? null;
        s.events.push(event);
        s.events = s.events.slice(-1500);
        return;
      }
      s.events.push(event);
      if (s.events.length > 1200) s.events = s.events.slice(-800);
      if (event.type === 'tool/result' || event.type === 'assistant/message') evaluate(cfg, sid, s);
    } catch (error) { logTo(cfg, `session/event error: ${error && error.message}`); }
  });

  // CS-SDK：人工输入应解除禁工具窗口（否则总裁插话后席位仍被卡着）
  ctx.on('agent/inbox/claimed', ({ agent, message } = {}) => {
    try {
      const sid = agent && agent.session && agent.session.id;
      const s = sid ? SESSIONS.get(sid) : null;
      const kind = message && message.source && message.source.kind;
      if (s && kind === 'user' && s.denyUntil) {
        logTo(cfg, `sid=${sid} 收到人工输入 ⇒ 解除无工具窗口`);
        s.denyUntil = 0;
      }
    } catch (error) { logTo(cfg, `inbox/claimed error: ${error && error.message}`); }
  });

  ctx.on('tools/pre-execute', async (exec, next) => {
    try {
      const sess = (exec && exec.agent && exec.agent.session) || (exec && exec.session) || null;
      const sid = sess && sess.id;
      const s = sid ? SESSIONS.get(sid) : null;
      const scope = (s && Array.isArray(s.denyTools)) ? s.denyTools
        : (Array.isArray(cfg.denyOnlyTools) ? cfg.denyOnlyTools : []);
      const inScope = scope.length === 0 || scope.includes(exec && exec.name);   // C15：默认只禁 bash；主导占比高时收窄到主导工具
      if (s && cfg.enabled && !cfg.dryRun && Date.now() < s.denyUntil && inScope) {
        logTo(cfg, `sid=${sid} 工具调用被拦（无工具窗口）：${exec && exec.name}`);
        return { kind: 'deny', reason: '该会话刚被判为空转循环：本轮请直接给出结论，不要调用工具' };
      }
    } catch (error) { logTo(cfg, `pre-execute error: ${error && error.message}`); }
    return next();
  });

  // CS-SDK（2026-10-14）指出两处真 bug，此处重构修掉：
  //   · C5 归属：W1 的判决被记到 `s.currentTurn`（进行中的新轮）⇒ 变成"用上一轮证据给新轮定罪"
  //   · C8 成熟窗口：原代码在第 8 行就 return ⇒ 短轮永远走不到 W1（W1 形同未上线）
  // 修法：W1 独立评估（只认已完成轮、归属最后一个已完成轮、不受成熟窗口限制）；成熟窗口仅约束单轮判定。
  function evaluate(cfg2, sid, s) {
    const per = metricsFromEvents(s.events);
    const turns = [...per.keys()].sort((a, b) => a - b);
    const doneTurns = turns.filter((t) => s.completed.has(t));

    // (1) 跨轮 W1：只认已完成轮，归属最后一个已完成轮，不看当前轮是否"成熟"
    if (doneTurns.length) {
      const convicted = doneTurns[doneTurns.length - 1];
      const key = `w1:${convicted}`;
      if (!s.judged.has(key)) {
        const w = judgeWindow(per, doneTurns, cfg2);
        if (w.loop) {
          s.judged.add(key);
          act(cfg2, sid, s, convicted, w.signals, { ...w.detail, source: 'W1' });
          return;
        }
      }
    }

    // (1b) 跨轮 S6「正文复读」：补 W1/S5 的零正文盲区（每轮都吐字节相同正文的复读）
    if (doneTurns.length) {
      const convicted = doneTurns[doneTurns.length - 1];
      const key = `s6:${convicted}`;
      if (!s.judged.has(key)) {
        const b = judgeBody(per, doneTurns, cfg2);
        if (b.loop) {
          s.judged.add(key);
          act(cfg2, sid, s, convicted, b.signals, { ...b.detail, source: 'S6' });
          return;
        }
      }
    }

    // (2) 单轮判定：受成熟窗口约束（避免刚起步就动手）
    const turn = s.currentTurn;
    if (turn === null || turn === undefined || !per.has(turn)) return;
    const m = per.get(turn);
    const spanMin = (m.firstTs && m.lastTs) ? (m.lastTs - m.firstTs) / 60000 : 0;
    if (spanMin * 60 < cfg2.matureSeconds) return;
    const tkey = `t:${turn}`;
    if (s.judged.has(tkey)) return;
    const v = judgeTurn(m, { ...cfg2, ownSessionId: String(sid) });   // H2：传**完整**本会话 id
    if (!v.loop) return;
    s.judged.add(tkey);
    act(cfg2, sid, s, turn, v.signals, { ...v.detail, source: 'turn' });
  }

  /** 判定之后的一切动作（台账/通报/断路器/恢复），convicted = 被定罪的轮号。 */
  function act(cfg2, sid, s, convicted, signals, detail) {
    // 名单制（总裁 2026-10-15 裁）：includeSessions 非空时，名册外会话一律不动作（判定仍落台账）
    const inc = Array.isArray(cfg2.includeSessions) ? cfg2.includeSessions : [];
    if (inc.length && !inc.some((p) => String(sid).startsWith(String(p)))) {
      logTo(cfg2, `sid=${sid} turn=${convicted} 判为循环 ${signals.join(',')} ⇒ [不在名单] 仅记录，不动作`);
      return;
    }
    // 席位豁免（CS-SDK §10：不要对 CS-SDK/CS-CLI/CS-BRG 开恢复）
    const excluded = (Array.isArray(cfg2.excludeSessions) ? cfg2.excludeSessions : [])
      .some((p) => String(sid).startsWith(String(p)));
    if (excluded) {
      logTo(cfg2, `sid=${sid} turn=${convicted} 判为循环 ${signals.join(',')} ⇒ [席位豁免] 仅记录，不动作`);
      return;
    }
    const now = Date.now();
    s.recoveries = s.recoveries.filter((t) => now - t < 10 * 60 * 1000);
    const base = `sid=${sid} turn=${convicted} 判为循环 ${signals.join(',')} ${JSON.stringify(detail)}`;
    if (!cfg2.enabled) { logTo(cfg2, `${base} ⇒ [未启用] 仅记录`); return; }
    if (s.recoveries.length >= cfg2.maxRecoveriesPer10min) {
      logTo(cfg2, `${base} ⇒ 断路器：10 分钟内已恢复 ${s.recoveries.length} 次，停止自动恢复（只告警）`);
      notify(cfg2, `【空转断路器】会话 ${sid} 10 分钟内第 ${s.recoveries.length + 1} 次判定为空转，已停止自动恢复，请人工介入。`);
      return;
    }
    if (cfg2.dryRun) {
      logTo(cfg2, `${base} ⇒ [dryRun] 本应：中断第 ${convicted} 轮 + 注入结论指令`
        + (cfg2.denyOnlyTools && cfg2.denyOnlyTools.length ? ` + 仅禁 ${cfg2.denyOnlyTools.join('/')} ${cfg2.denyToolsMinutes} 分钟` : ` + ${cfg2.denyToolsMinutes} 分钟无工具窗口`));
      return;
    }
    s.recoveries.push(now);
    s.denyUntil = now + cfg2.denyToolsMinutes * 60 * 1000;
    // C15 后半段（CS-SDK 指出此前只在 DEFAULTS、pre-execute 未用）：主导组占比 ≥denyDominantShare
    // 时把禁工具范围收窄到该主导工具，否则用 denyOnlyTools。
    let scopeTools = Array.isArray(cfg2.denyOnlyTools) ? cfg2.denyOnlyTools.slice() : [];
    const share = (detail && detail.calls) ? (detail.sameActionRepeat || 0) / detail.calls : 0;
    if (cfg2.narrowDenyToDominant && detail && detail.dominantTool && share >= cfg2.denyDominantShare) {
      scopeTools = [detail.dominantTool];
    }
    s.denyTools = scopeTools;
    logTo(cfg2, `sid=${sid} 本会话禁工具范围 = ${scopeTools.length ? scopeTools.join('/') : '全域'}（主导占比 ${share.toFixed(2)}）`);
    logTo(cfg2, `${base} ⇒ 执行恢复：cancel + 注入结论指令 + 无工具窗口 ${cfg2.denyToolsMinutes} 分钟`);
    notify(cfg2, `【空转自动恢复】会话 ${sid} 第 ${convicted} 轮判为循环（${signals.join(',')}）。已中断该轮、要求只给结论。`);
    // 恢复动作腿（2026-10-15 15:31 线上事故修复）：
    //   · 不得同步跑在 session/event 发布周期内 —— append 重入被核心拒绝
    //     （"session append cannot reenter while another append is being published"）；
    //   · cancel 必须先于注入（先止血）——旧版顺序相反且共用一个 try，
    //     followup 一抛 cancel 根本不执行，被判轮继续空转；
    //   · 每腿独立捕获 + 退避重试；最终失败撤回 judged 标记允许判罪器复火并告警。
    const judgedKey = detail && detail.source === 'W1' ? `w1:${convicted}`
      : (detail && detail.source === 'S6' ? `s6:${convicted}` : `t:${convicted}`);
    const retries = Math.max(1, Number(cfg2.recoverRetries) || 5);
    const retryMs = Math.max(1, Number(cfg2.recoverRetryMs) || 500);
    const later = (fn, ms) => { const t = setTimeout(fn, ms); if (t && typeof t.unref === 'function') t.unref(); };
    // ⑥ 禁窗到期腿（2026-10-16 总裁批）：解 deny 与 goal rearm 对销一刀切齐。
    //    只撤销**自己 cancel 触发**的驱动器联动 pause——revision 恰 +1 比对是防顶撞总裁的门；
    //    不监听 goal/change、不读 goal 内容。一切失败路径全 catch 降级为兜底驱动消息。
    const fallbackDrive = (why) => {
      logTo(cfg2, `sid=${sid} 禁窗到期：${why} ⇒ 发兜底驱动消息`);
      let agent;
      try { agent = ctx.agents && typeof ctx.agents.get === 'function' ? ctx.agents.get(sid) : undefined; } catch { /* ignore */ }
      if (agent && typeof agent.followup === 'function') {
        try {
          const r = agent.followup(createUserMessage({
            content: [{ type: 'text', text: '【空转看门狗】你刚才因重复无进展被自动中断，工具已解禁。检查你被打断前在做什么，继续推进，或向总裁汇报卡点。' }],
            source: { kind: 'session-mail' },
          }));
          if (r && typeof r.catch === 'function') r.catch((e) => logTo(cfg2, `兜底驱动消息异步失败: ${e && e.message}`));
        } catch (error) { logTo(cfg2, `兜底驱动消息失败: ${error && error.message}`); }
      }
    };
    const rearmGoal = () => {
      const snap = s.rearm; s.rearm = undefined;
      const wasCancelled = !!s.cancelledAt; s.cancelledAt = 0;
      if (!wasCancelled) return;   // cancel 未成功过（恢复失败已另行告警）：腿静默退役，不发消息
      if (!snap) { fallbackDrive('cancel 前无 goal 快照（无 goal 或非 active）'); return; }
      let goalsSvc;
      try { goalsSvc = ctx.goals; } catch { goalsSvc = undefined; }
      if (!goalsSvc || typeof goalsSvc.get !== 'function' || typeof goalsSvc.resume !== 'function') {
        fallbackDrive('goals 服务不可用'); return;
      }
      let agent;
      try { agent = ctx.agents && typeof ctx.agents.get === 'function' ? ctx.agents.get(sid) : undefined; } catch { /* ignore */ }
      if (!agent) { fallbackDrive('agent 不在线'); return; }
      let now;
      try { now = goalsSvc.get(agent); } catch (error) {
        logTo(cfg2, `sid=${sid} rearm 复核 goals.get 失败: ${error && error.message}`);
        fallbackDrive('goals.get 失败'); return;
      }
      const budgetOk = !(now && Number.isFinite(now.roundsStarted) && Number.isFinite(now.maxGoalRounds))
        || now.roundsStarted < now.maxGoalRounds;
      if (!now || now.id !== snap.id || now.phase !== 'paused' || now.revision !== snap.revision + 1 || !budgetOk) {
        fallbackDrive(`goal 状态已变（id/phase/revision/预算不符；总裁或模型可能已处理）⇒ 不对销`);
        return;
      }
      try {
        goalsSvc.resume(agent, { id: now.id, revision: now.revision });
        logTo(cfg2, `sid=${sid} 禁窗到期：goal ${now.id} 已自动 rearm（revision ${snap.revision}→${now.revision}）`);
      } catch (error) {
        logTo(cfg2, `sid=${sid} goal resume 抛错: ${error && error.message}`);
        fallbackDrive('resume 抛错');
      }
    };
    const recover = (attempt) => {
      let agent;
      try { agent = ctx.agents && typeof ctx.agents.get === 'function' ? ctx.agents.get(sid) : undefined; }
      catch (error) { logTo(cfg2, `恢复动作失败(第${attempt}次·取 agent): ${error && error.message}`); }
      if (!agent) logTo(cfg2, `恢复动作失败(第${attempt}次): agent 不在线（ctx.agents.get 未命中）`);
      let cancelOk = false;
      let injectOk = false;
      if (agent && typeof agent.cancel === 'function') {
        // ⑥ rearm 对销快照（仅首次）：cancel 前记录 goal 视图；active+armed 才记，其余记 null（到期走兜底）
        if (s.rearm === undefined) {
          try {
            const gs = ctx.goals && typeof ctx.goals.get === 'function' ? ctx.goals.get(agent) : undefined;
            s.rearm = (gs && gs.phase === 'active' && gs.activation === 'armed')
              ? { id: gs.id, revision: gs.revision } : null;
          } catch (error) { s.rearm = null; logTo(cfg2, `rearm 快照失败（到期走兜底）: ${error && error.message}`); }
        }
        try {
          const r = agent.cancel({ kind: 'hook', reason: 'loop-recovery/idle-spin' }, { keepInbox: true });
          if (r && typeof r.catch === 'function') r.catch((e) => logTo(cfg2, `恢复动作 cancel 异步失败: ${e && e.message}`));
          cancelOk = true;
          s.cancelledAt = Date.now();
        } catch (error) { logTo(cfg2, `恢复动作失败(第${attempt}次·cancel): ${error && error.message}`); }
      }
      if (agent && typeof agent.followup === 'function') {
        try {
          const r = agent.followup(createUserMessage({
            content: [{ type: 'text', text: '【已自动中断空转】本轮被判为无进展循环。现在只用 ≤5 行回答：①已有结论 ②缺什么 ③下一步唯一动作。本轮禁止调用工具。' }],
            source: { kind: 'session-mail' },
          }));
          if (r && typeof r.catch === 'function') r.catch((e) => logTo(cfg2, `恢复动作注入异步失败: ${e && e.message}`));
          injectOk = true;
        } catch (error) { logTo(cfg2, `恢复动作失败(第${attempt}次·注入): ${error && error.message}`); }
      }
      if (cancelOk && injectOk) {
        if (attempt > 1) logTo(cfg2, `sid=${sid} 恢复动作第 ${attempt} 次成功`);
        return;
      }
      if (attempt < retries) { later(() => recover(attempt + 1), retryMs * attempt); return; }
      s.judged.delete(judgedKey);
      logTo(cfg2, `sid=${sid} turn=${convicted} 恢复动作最终失败（${retries} 次）⇒ 撤回 judged 标记允许复火`);
      notify(cfg2, `【空转恢复失败】会话 ${sid} 第 ${convicted} 轮判为循环，自动恢复动作 ${retries} 次均失败，请人工介入。`);
    };
    // ⑥ 禁窗到期腿注册（与解 deny 同一时点一刀切齐；序号防多次定罪时旧腿抢跑新快照）
    s.rearmSeq = (s.rearmSeq || 0) + 1;
    const mySeq = s.rearmSeq;
    later(() => { if (mySeq === s.rearmSeq) rearmGoal(); }, cfg2.denyToolsMinutes * 60 * 1000);
    later(() => recover(1), 0);
  }
}

export { apply, inject, name };
