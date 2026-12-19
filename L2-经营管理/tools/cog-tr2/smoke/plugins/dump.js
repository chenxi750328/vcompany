// 探针：dump pre-step payload/decision 真实形状
export const name = 'dump';
export const inject = () => {};
export async function apply(ctx) {
  ctx.on('agent/pre-step', async (payload, next) => {
    const decision = await next();
    const fs = await import('node:fs');
    const dir = process.env.DSH_HOME || '.';
    fs.mkdirSync(dir + '/dump', { recursive: true });
    const n = fs.existsSync(dir + '/dump/decision.json') ? 2 : 1;
    fs.writeFileSync(dir + '/dump/decision' + n + '.json', JSON.stringify({ payload, decision }, (k, v) => typeof v === 'bigint' ? String(v) : v, 1));
    if (n === 1) ctx.logger('info')?.('dump: 已落盘 decision 形状');
    return decision;
  });
}
