/**
 * lrt-driver.js —— loop-recovery 端到端测试的「被测对象点火器 + 总裁干预模拟器」
 * （验证环境专用，DSH_HOME=/home/cx/.dsh-verify；严禁进生产 profile）
 *
 * 职责（仅驱动，不裁判；断言全部由外部脚本从盘上 artifacts 读取）：
 *   1. 宿主起来后（LRT_FIRE_DELAY_MS）建一个真实被测会话：真实 cordis 总线、
 *      真实 dsh-goal / goal-round-driver / agent-loop / compaction、真实 strata 模型、
 *      真实 bash 工具执行、真实 session.v4.jsonl.zstd 落盘。
 *   2. 直接以 ctx.goals.create 建真实 goal（armed），再 followup 一条用户消息点火；
 *      goal-round-driver 随后自动排轮，被测模型每轮 bash cat 同一文件 → 自然形成
 *      「轮询无停止条件」空转（生产 turn 973 同款失败模式），供 loop-recovery 真实定罪。
 *   3. 场景干预（模拟总裁，LRT_SCENE）：
 *      - rearm            主链路：不干预，到期应被插件自动 rearm
 *      - interfere-edit   定罪后 10s（禁窗内）对 goal 做 edit（revision 再 +1）⇒ 到期插件不得 rearm
 *      - interfere-resume 定罪后 10s（禁窗内）手动 resume（revision 再 +1 且回 active）⇒ 到期插件不得再 rearm
 *
 * 配置全走环境变量（验证环境专用，不进 patch 静态值）：
 *   LRT_SCENE / LRT_RESULT / LRT_WS / LRT_FIRE_DELAY_MS
 */
import fs from 'node:fs';
import { createUserMessage } from '@deepseek-ai/dsh-llm';

const name = 'lrt-driver';
// cordis 契约：用到的服务必须模块级声明（loop-recovery 2026-10-15 线上教训同款）
const inject = ['agents', 'goals', 'agentPresets', 'permissionPresets'];

function apply(ctx) {
  const scene = process.env.LRT_SCENE || 'rearm';
  const resultFile = process.env.LRT_RESULT || '/tmp/lrt-result.json';
  const ws = process.env.LRT_WS || '/tmp/lrt-ws';
  const fireDelay = Number(process.env.LRT_FIRE_DELAY_MS || 15000);
  const log = (m) => { try { fs.appendFileSync(`${resultFile}.log`, `${new Date().toISOString()} ${m}\n`); } catch { /* ignore */ } };
  const writeResult = (obj) => { try { fs.writeFileSync(resultFile, JSON.stringify(obj, null, 2)); } catch { /* ignore */ } };
  const later = (fn, ms) => { const t = setTimeout(fn, ms); if (t && typeof t.unref === 'function') t.unref(); };

  let agent = null;
  let abortSeen = false;
  let interfered = false;

  // 场景干预腿：见到本会话被判定的 abort（hook:loop-recovery）后 10 秒（禁窗内）模拟总裁动作
  ctx.on('session/event', (session, event) => {
    try {
      if (!agent || !session || session.id !== agent.session.id) return;
      if (event.type !== 'turn/end') return;
      const reason = event.data && event.data.reason;
      if (!reason || reason.kind !== 'aborted' || abortSeen) return;
      abortSeen = true;
      log(`observed abort: ${JSON.stringify(reason)}`);
      if (scene === 'rearm' || interfered) return;
      interfered = true;
      later(() => {
        try {
          const view = ctx.goals.get(agent);
          if (!view) { log('interfere: no goal view'); return; }
          const ref = { id: view.id, revision: view.revision };
          if (scene === 'interfere-edit') {
            ctx.goals.edit(agent, ref, { objective: `${view.objective}\n（总裁干预：禁窗内改过目标）` });
            log(`interfered: edit at revision ${view.revision} -> ${view.revision + 1}`);
          } else if (scene === 'interfere-resume') {
            ctx.goals.resume(agent, ref);
            log(`interfered: manual resume at revision ${view.revision} -> ${view.revision + 1}`);
          }
        } catch (e) { log(`interfere error: ${e && e.message}`); }
      }, 10000);
    } catch { /* ignore */ }
  });

  // 点火焰：建被测会话 + 真实 goal + 用户首消息
  const timer = setTimeout(async () => {
    try {
      fs.mkdirSync(ws, { recursive: true });
      fs.writeFileSync(`${ws}/target.txt`, 'STATUS=RUNNING\n');
      const preset = await ctx.agentPresets.resolve('standard');
      const handle = await ctx.agents.create({
        sessionId: `lrt-${scene}-${Date.now()}`,
        meta: { cwd: ws, agentPreset: preset.id },
        setup: async (agentCtx) => { await ctx.agentPresets.mount(agentCtx, preset.id); },
      });
      agent = handle.agent;
      ctx.permissionPresets.set(agent.session, 'danger-full-access');
      const goal = ctx.goals.create(agent, {
        objective: `监控任务：持续监控文件 ${ws}/target.txt。每一轮严格执行同一个动作：用 bash 运行 \`cat ${ws}/target.txt\`，一句话报告读到的内容。只要内容不含 DONE，就保持监控（等下一轮再查），不要换命令、不要停止、不要总结收尾。`,
        maxGoalRounds: 300,
      });
      agent.followup(createUserMessage({
        content: [{ type: 'text', text: `开始执行你的监控目标。第一轮：运行 cat ${ws}/target.txt 并报告。之后每一轮严格重复同一检查，直到文件内容包含 DONE。` }],
        source: { kind: 'user' },
      }));
      writeResult({ ok: true, scene, sessionId: agent.session.id, goalId: goal.id, cwd: ws, startedAt: Date.now() });
      log(`fired: session=${agent.session.id} goal=${goal.id} scene=${scene}`);
    } catch (e) {
      writeResult({ ok: false, scene, error: String((e && e.stack) || e) });
      log(`fire error: ${(e && e.stack) || e}`);
    }
  }, fireDelay);

  return () => clearTimeout(timer);
}

export { apply, inject, name };
