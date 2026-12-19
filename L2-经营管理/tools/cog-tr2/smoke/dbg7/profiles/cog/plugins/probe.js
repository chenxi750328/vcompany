export const name = 'probe';
export const inject = () => {};
export async function apply(ctx) {
  ctx.on('agent/pre-step', async (payload, next) => {
    let decision;
    try { decision = await next(); } catch (e) { throw e; }
    const fs = await import('node:fs');
    const safe = (v) => { try { return JSON.stringify(v, (k, x) => (typeof x === 'function' ? '[fn]' : x), 1); } catch (e) { return '[unserializable:' + e.message + ']'; } };
    const out = {
      payload: safe(payload),
      decisionKind: decision && decision.kind,
      decisionKeys: decision && Object.keys(decision),
      decision: safe(decision),
    };
    fs.mkdirSync('/home/cx/dptest/tools/cog-tr2/smoke/probe-out', { recursive: true });
    fs.writeFileSync('/home/cx/dptest/tools/cog-tr2/smoke/probe-out/probe-' + Date.now() + '.json', JSON.stringify(out));
    return decision;
  });
}
