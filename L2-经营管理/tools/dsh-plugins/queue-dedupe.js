/**
 * queue-dedupe —— /queue-dedupe <会话id> [dryrun|run]
 *
 * 背景（2026-10-18）：session-mail 投递去重因一行坏台账失效，把同一批消息重复投进各会话的
 * inbox 队列——DP 11,094 条里只有 97 种不同内容、QWFN 5,450 条里只有 70 种。clear() 会误删
 * 唯一内容，所以这里按【内容】去重：每种内容只留最新 1 条，另外丢掉空转/看门狗噪音。
 *
 * 安全默认：留空 = 预演（只报告 + 导出清单，不动队列）；必须显式 run 才真改。
 * 一次性：用 inbox.splice(target, 0, N, kept) 把整条队列重写为去重后的结果（一条事件，不逐条删）。
 *
 * 回滚：预演会打印 kept/dropped 数量；真跑前自动把「被删清单」落盘到 reports/。
 */
import fs from 'node:fs';
import path from 'node:path';

const name = 'queue-dedupe';
const inject = ['commands', 'agents', 'sessionQuery'];

const REPORT_DIR = '/home/cx/dptest/reports';

const DEFAULTS = {
  enabled: true,
  // 视为纯噪音、一律丢弃的内容特征（loop-recovery 的注入消息）
  junkPatterns: ['from loop-recovery', '空转断路器', '空转看门狗', '空转自动恢复', '已自动中断空转', '【空转恢复失败】', 'loop-recovery/idle-spin'],
  reportDir: REPORT_DIR,
};


function titleOf(sid) {
  try {
    const f = `/home/cx/.dsh-02/storages/session_projcache/sessions/session-${String(sid).replace(/^session-/, '')}.json`;
    const j = JSON.parse(fs.readFileSync(f, 'utf-8'));
    const t = ((j.record || {}).rows || {}).title;
    return (t && typeof t.val === 'string') ? t.val : null;
  } catch { return null; }
}

/** 允许传裸 uuid 或带 session- 前缀；也接受省略（用当前会话）。 */
function resolveAgent(agents, sid) {
  if (!agents?.get) return null;
  const bare = String(sid).replace(/^session-/, '');
  for (const cand of [sid, bare, `session-${bare}`]) {
    const a = agents.get(cand);
    if (a) return { agent: a, sid: cand };
  }
  return null;
}

function textOf(msg) {
  const blocks = msg && msg.content;
  if (!Array.isArray(blocks)) return '';
  return blocks.map((b) => (b && typeof b.text === 'string' ? b.text : '')).join('');
}

function classify(list, junkPatterns, processed) {
  const byText = new Map(); // normalized text -> last index (newest wins)
  const junk = [];
  const dup = [];
  const stale = [];
  list.forEach((m, i) => {
    const t = textOf(m).replace(/\s+/g, ' ').trim();
    if (!t) { junk.push({ i, why: 'empty' }); return; }
    if (junkPatterns.some((p) => t.includes(p))) { junk.push({ i, why: 'noise', text: t.slice(0, 80) }); return; }
    // 已经作为 user/message 出现在会话里 ⇒ 已被处理过，历史残留，不再重投
    if (processed && processed.has(t)) { stale.push({ i, text: t.slice(0, 80) }); return; }
    if (byText.has(t)) { dup.push({ i, text: t.slice(0, 80), keptAt: byText.get(t) }); }
    byText.set(t, i);          // 后出现的覆盖 ⇒ 保留最新
  });
  // 保留：每种内容的最新一条（按原顺序）
  const keepIdx = new Set();
  for (const [t, i] of byText) {
    // 若该条已被后面同文本覆盖，这里拿到的就是最新的 i
    keepIdx.add(i);
  }
  const keep = list.filter((_, i) => keepIdx.has(i));
  return { keep, junk, dup, stale };
}

function summarize(sid, list, junkPatterns, processed) {
  const { keep, junk, dup, stale } = classify(list, junkPatterns, processed);
  return {
    sessions: sid,
    before: list.length,
    after: keep.length,
    droppedDuplicates: list.length - keep.length - junk.length,
    droppedNoise: junk.filter((j) => j.why === 'noise').length,
    droppedEmpty: junk.filter((j) => j.why === 'empty').length,
    droppedProcessed: stale.length,
    keep, junk, dup, stale,
  };
}

function sample(t) {
  const flat = String(t || '').replace(/\s+/g, ' ');
  return flat.length > 72 ? flat.slice(0, 72) + '…' : flat;
}

async function run(cfg, args, ctx, invocation) {
  const tokens = String(args || '').trim().split(/\s+/).filter(Boolean);
  const dry = !tokens.includes('run');
  // 在哪个会话里敲就默认清哪个会话：不需要记会话 ID
  const explicit = tokens.find((t) => t !== 'run' && t !== 'dryrun');
  const self = invocation?.agent?.session?.id ?? invocation?.agent?.id ?? null;
  const want = explicit || self;
  if (!want) return { kind: 'error', text: '用法：在本会话里直接敲 /queue-dedupe（预演）或 /queue-dedupe run（真改）' };

  const agents = ctx.agents;
  const resolved = resolveAgent(agents, want);
  if (!resolved) {
    return { kind: 'error', text: `找不到会话 ${want}（它可能没加载；先在界面里打开那个会话再试）` };
  }
  const { agent, sid } = resolved;
  const inbox = agent.inbox;
  if (!inbox || typeof inbox.splice !== 'function') return { kind: 'error', text: `会话 ${sid} 的 inbox 不可用` };

  // 已处理判据：该会话里已经作为 user/message 出现过的内容 ⇒ 已在队列外处理过，不再重投
  const norm = (t) => String(t || '').replace(/\s+/g, ' ').trim();
  let processed = null;
  let pnote = '';
  try {
    const docs = await ctx.sessionQuery?.filterEvents?.(sid, [{ kind: 'type', values: ['user/message'] }]);
    if (Array.isArray(docs)) processed = new Set(docs.map((d) => norm(d && d.text)));
    else pnote = '（sessionQuery 不可用，未过滤"已处理"消息）';
  } catch (e) {
    pnote = `（读取已处理消息失败：${String(e).slice(0, 60)}）`;
  }

  const nextTurn = Array.from(inbox.nextTurn || []);
  const nextStep = Array.from(inbox.nextStep || []);
  const rTurn = summarize(sid, nextTurn, cfg.junkPatterns, processed);
  const rStep = summarize(sid, nextStep, cfg.junkPatterns, processed);

  const title = titleOf(sid);
  const who = `${sid}${title ? `「${title}」` : ''}`;
  const lines = [`queue-dedupe 目标：${who}${dry ? '（预演，不改动）' : '（RUN，真改）'}`, ``];
  lines.push(`next-turn：${rTurn.before} → 保留 ${rTurn.after}（删重复 ${rTurn.droppedDuplicates}、已处理过 ${rTurn.droppedProcessed}、噪音 ${rTurn.droppedNoise}、空 ${rTurn.droppedEmpty}）${pnote}`);
  if (rStep.before) lines.push(`next-step：${rStep.before} → 保留 ${rStep.after}（删重复 ${rStep.droppedDuplicates}、已处理过 ${rStep.droppedProcessed}、噪音 ${rStep.droppedNoise}）`);
  const keptTexts = new Set(rTurn.keep.map((m) => sample(textOf(m))));
  lines.push(`保留内容的样例（最多 8 条）：`);
  for (const t of Array.from(keptTexts).slice(0, 8)) lines.push(`  · ${t}`);

  // 清单落盘（预演也落盘，便于人工过目）
  try {
    fs.mkdirSync(cfg.reportDir, { recursive: true });
    const stamp = new Date().toISOString().replace(/[:.]/g, '-');
    const file = path.join(cfg.reportDir, `queue-dedupe-${sid.replace(/^session-/, '').slice(0, 8)}-${stamp}${dry ? '-preview' : ''}.json`);
    fs.writeFileSync(file, JSON.stringify({
      session: sid, dry, at: new Date().toISOString(),
      nextTurn: { before: rTurn.before, after: rTurn.after },
      keep: rTurn.keep.map((m) => ({ id: m.id, text: sample(textOf(m)) })),
      dropped: rTurn.dup.map((d) => d.text),
      noise: rTurn.junk.map((j) => j.text || j.why),
      alreadyProcessed: rTurn.stale.map((x) => x.text),
    }, null, 1));
    lines.push(``, `清单：${file}`);
  } catch (e) {
    lines.push(``, `清单落盘失败：${String(e)}`);
  }

  if (dry) {
    lines.push(``, `预演结束，未改动任何队列。确认无误后在本会话执行：/queue-dedupe run`);
    return { kind: 'success', text: lines.join('\n') };
  }

  // 真改：先 next-step 再 next-turn（与 clear() 的顺序一致），各一条 splice
  let removed = 0;
  if (rStep.before !== rStep.after) {
    removed += (inbox.splice('next-step', 0, rStep.before, rStep.keep) || []).length;
  }
  if (rTurn.before !== rTurn.after) {
    removed += (inbox.splice('next-turn', 0, rTurn.before, rTurn.keep) || []).length;
  }
  const afterTurn = Array.from(inbox.nextTurn || []).length;
  lines.push(``, `已重写：移除 ${removed} 条，现队列 next-turn=${afterTurn}`);
  try { ctx.logger?.info?.(`queue-dedupe ${sid}: removed ${removed}, left ${afterTurn}`); } catch { /* ignore */ }
  return { kind: 'success', text: lines.join('\n') };
}

export function apply(ctx, config) {
  const cfg = { ...DEFAULTS, ...(config || {}) };
  if (!cfg.enabled) return;
  ctx.effect(function* () {
    yield ctx.commands.register({
      name: 'queue-dedupe',
      description: '清本会话排队里的重复副本、已处理过的历史消息、空转噪音；留空=预演，run=真改',
      input: { hint: '留空=预演当前会话；run=真改' },
      // 契约（dsh-commands/types):rawInput = 命令名之后的确切文本；args 属于 command/run 事件而非 invocation
      handler: (invocation) => run(cfg, invocation?.rawInput ?? '', ctx, invocation),
    });
  }, 'queue-dedupe lifecycle');
  try { ctx.logger?.info?.('[queue-dedupe] 插件已加载（/queue-dedupe 已注册）'); } catch { /* ignore */ }
}

export { inject, name };
