/**
 * 复算：用 mock ctx 验证 browserctl 插件的注册逻辑（不依赖真实 harness）
 * 运行：node tools/browserctl/plugin-selftest.mjs
 */
import { spawn } from "node:child_process";

const mod = await import("/home/cx/dptest/browserctl-plugin/lib/index.mjs");

const registered = [];
const ctx = {
  logger: (n) => (msg) => console.log(`[${n}] ${msg}`),
  get: (k) => (k === "skills" ? { register: (s) => { registered.push("skill:" + s.name); return () => {}; } } : undefined),
  tools: { register: (t) => { registered.push("tool:" + t.name); return () => {}; } },
  on: (ev, fn) => { ctx._handlers = { ...(ctx._handlers || {}), [ev]: fn }; return () => {}; },
  effect: (fn) => fn(),
};

mod.apply(ctx, { lazyTools: true });
console.log("lazy 阶段注册:", registered);

// 模拟 skill 调用
ctx._handlers["tools/result"]({ name: "skill", arguments: { name: "browserctl" } }, { isError: false });
console.log("skill 调用后注册:", registered);

// 真实执行一次 browser_open
const tool = registered.filter((r) => r.startsWith("tool:"));
const r = await runCtl(["open", "http://127.0.0.1:8300"]);
console.log("browser_open 真实执行:", r.ok, r.data.title);

function runCtl(args) {
  return new Promise((resolve) => {
    const p = spawn("node", ["/home/cx/dptest/tools/browserctl/ctl.mjs", ...args], { capture_output: true, timeout: 60000 });
    let out = "";
    p.stdout.on("data", (c) => (out += c));
    p.stderr.on("data", (c) => (out += c));
    p.on("exit", (code) => resolve({ ok: code === 0, data: JSON.parse(out || "{}") }));
  });
}
