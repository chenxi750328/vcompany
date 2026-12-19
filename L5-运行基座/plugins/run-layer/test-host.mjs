// 宿主桩：不启 DSH，直接调 apply 验证 5 个工具注册
const reg = [];
const ctx = { tools: { register: (t, origin) => reg.push({ name: t.name, origin, hasExec: typeof t.execute === "function", params: Object.keys(t.parameters || {}) }) } };
const mod = await import("./lib/index.js");
const apply = mod.apply || mod.default;
if (typeof apply !== "function") { console.log("ERR: no apply export", Object.keys(mod)); process.exit(2); }
apply(ctx);
console.log(JSON.stringify({ registered: reg.length, tools: reg }, null, 1));
const ok = reg.length === 5 && reg.every(r => r.hasExec);
console.log("inject =", JSON.stringify(mod.inject || null));
process.exit(ok ? 0 : 1);
