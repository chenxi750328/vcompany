/**
 * strata-sampling 插件离线单测：不需要 DSH 运行实例，直接验 handler 行为。
 * 运行：node /home/cx/dptest/tools/test-strata-sampling.mjs
 */
import fs from 'node:fs';

const PLUGIN = '/home/cx/.dsh-02/profiles/web/plugins/strata-sampling.js';
const CONF = '/home/cx/dptest/config/strata-sampling.json';
const mod = await import(`file://${PLUGIN}?t=${Date.now()}`);

let handler;
const logger = Object.assign(() => {}, { info: () => {}, warn: () => {} });
const ctx = { logger: () => logger, on: (event, fn) => { if (event === 'agent/request') handler = fn; } };

mod.apply(ctx, {
  provider: 'strata',
  temperature: 0.3,
  file: CONF,
  audit: '/tmp/strata-sampling-test-audit.log',
});

const results = [];
const call = async (resolved) => handler({}, async () => resolved);

// 1. strata 座位、无显式 temperature ⇒ 注入配置值
let out = await call({ provider: 'strata', model: 'qwen3.8-flash-next-q2_0' });
results.push(['strata+无显式值 ⇒ 注入 0.3', out.temperature === 0.3, JSON.stringify(out)]);

// 2. 其他 provider 不受影响
out = await call({ provider: 'deepseek-official', model: 'deepseek-v4-flash' });
results.push(['deepseek 座位不受影响', out.temperature === undefined, JSON.stringify(out)]);

// 3. 已有显式 temperature ⇒ 不覆盖
out = await call({ provider: 'strata', model: 'qwen3.8-flash-next-q2_0', temperature: 0.9 });
results.push(['显式值不被覆盖', out.temperature === 0.9, JSON.stringify(out)]);

// 4. enabled=false ⇒ 不注入（热配置生效性）
const saved = fs.readFileSync(CONF, 'utf8');
fs.writeFileSync(CONF, JSON.stringify({ ...JSON.parse(saved), enabled: false }, null, 2) + '\n');
await new Promise((r) => setTimeout(r, 20));
out = await call({ provider: 'strata', model: 'qwen3.8-flash-next-q2_0' });
results.push(['热配置 enabled=false ⇒ 不注入', out.temperature === undefined, JSON.stringify(out)]);

// 5. 改数字热生效（0.3 -> 0.55）
fs.writeFileSync(CONF, JSON.stringify({ enabled: true, temperature: 0.55, models: {} }, null, 2) + '\n');
await new Promise((r) => setTimeout(r, 20));
out = await call({ provider: 'strata', model: 'qwen3.8-flash-next-q2_0' });
results.push(['热配置改值 0.55 立即生效', out.temperature === 0.55, JSON.stringify(out)]);

// 6. 按模型覆盖
fs.writeFileSync(CONF, JSON.stringify({ enabled: true, temperature: 0.2, models: { 'qwen3.8-flash-next-q2_0': 0.45 } }, null, 2) + '\n');
await new Promise((r) => setTimeout(r, 20));
out = await call({ provider: 'strata', model: 'qwen3.8-flash-next-q2_0' });
results.push(['按模型覆盖 0.45', out.temperature === 0.45, JSON.stringify(out)]);

// 7. 越界值被拒（不注入、不炸）
fs.writeFileSync(CONF, JSON.stringify({ enabled: true, temperature: 9 }, null, 2) + '\n');
await new Promise((r) => setTimeout(r, 20));
out = await call({ provider: 'strata', model: 'qwen3.8-flash-next-q2_0' });
results.push(['越界值被拒且不注入', out.temperature === undefined, JSON.stringify(out)]);

// 8. 坏 JSON ⇒ 退回 profile 兜底值（不炸）
fs.writeFileSync(CONF, '{ broken json');
await new Promise((r) => setTimeout(r, 20));
handler = undefined;
mod.apply(ctx, { provider: 'strata', temperature: 0.33, file: CONF, audit: '/tmp/strata-sampling-test-audit.log' });
out = await call({ provider: 'strata', model: 'qwen3.8-flash-next-q2_0' });
results.push(['坏配置退回 YAML 兜底 0.33', out.temperature === 0.33, JSON.stringify(out)]);

fs.writeFileSync(CONF, saved); // 还原

let bad = 0;
for (const [label, ok, detail] of results) {
  if (!ok) bad++;
  console.log(`${ok ? '  ✅' : '  ✗ '} ${label}  ${ok ? '' : detail}`);
}
console.log(`\n  ${bad === 0 ? '全部通过' : bad + ' 项失败'} (${results.length} 项)`);
process.exit(bad === 0 ? 0 : 1);
