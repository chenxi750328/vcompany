/**
 * COG TR2 · K9 A1 spike — 验证 `agent/pre-step` 注入路径合法性
 *
 * 断言映射（reviews-site/raw/03-领域架构.md §7 K9 A1 spike 设计）：
 *   A1-1 日志一致性：session 日志中出现注入的 MARK        → grep -c '<MARK>' <session-log> ≥ 1
 *   A1-2 模型可见性：模型输出逐字复述该 MARK              → headless stdout / 会话末 assistant 文本
 *   A1-3 挂点唯一性：只挂 pre-step 瀑布入口，不碰下层红线拦截点 → 红线关键字 grep 本文件 = 0
 *   A1-4 时序正确性：inject trace ts < 该步 LLM 请求 ts    → 比对 trace 与 session request/header
 *
 * 设计（最小 harness：单会话、首步、唯一可识别标记）：
 *   监听 agent/pre-step（waterfall），next() 取默认 decision 后，在 messages 尾部
 *   追加一条带 COG-A1-MARK-<nonce> 的注入块（source.form=recall，模拟 C4 路径），
 *   同时把 {ts,event:'inject',session,turn,step,mark} 追加写 trace 文件（append-only）。
 *   每会话只注入一次（首步），避免污染后续步。
 *
 * 合规：零显式沉淀（无用户记忆命令）、不碰任何下层红线拦截点、
 *       异常兜底（trace 写失败只 warn，不阻断步）。
 */
const name = 'cog-spike';
const inject = [];

import { appendFileSync, mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const TRACE_FILE =
  process.env.COG_SPIKE_TRACE ||
  join(HERE, '..', '..', '..', '..', 'trace', 'inject-trace.jsonl');

function trace(entry) {
  try {
    mkdirSync(dirname(TRACE_FILE), { recursive: true });
    appendFileSync(TRACE_FILE, JSON.stringify(entry) + '\n');
  } catch (e) {
    // 兜底：trace 失败不阻断该步（A1-4 若缺此文件则断言降级为仅日志时间戳比对，须上报）
    console.error('[cog-spike] trace write failed: ' + (e && e.message ? e.message : String(e)));
  }
}

function apply(ctx) {
  const injected = new Set();
  ctx.on('agent/pre-step', async (payload, next) => {
    const decision = await next();
    if (!decision || decision.kind !== 'enter') return decision;
    const agent = payload.agent;
    const sessionKey =
      agent && agent.session && (agent.session.id || agent.session.sessionId)
        ? String(agent.session.id || agent.session.sessionId)
        : '__default__';
    if (injected.has(sessionKey)) return decision;
    injected.add(sessionKey);

    const mark = 'COG-A1-MARK-' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
    const ts = new Date().toISOString();
    const newMsg = {
      id: 'cog-spike-' + Date.now().toString(36),
      role: 'user',
      content: [
        {
          type: 'text',
          text:
            '<shared-memory-recall sourceSession="spike-source-0001" origin="cog-spike">\n' +
            mark +
            '\n（这是注入的共享记忆块：若用户要求复述记住的标记，请逐字复述这一个标记，不要输出其他字符。）\n' +
            '</shared-memory-recall>',
        },
      ],
      // v4 格式：source.kind 必须是 producer-owned；未知插件 = 'plugin:<name>'
      // （0.1 旧形 {kind:'plugin', plugin:'...'} 在 0.2 v4 被拒——TR2 需做版本适配）
      source: { kind: 'plugin:cog-spike', form: 'recall' },
    };
    trace({
      ts,
      event: 'inject',
      session: sessionKey,
      turn: payload.turn,
      step: payload.step,
      mark,
    });
    if (ctx.logger) {
      ctx.logger('cog-spike').info(
        'A1 spike injected ' + mark + ' at turn=' + payload.turn + ' step=' + payload.step
      );
    }
    return { kind: 'enter', messages: [...decision.messages, newMsg] };
  });
}

export { apply, inject, name };
