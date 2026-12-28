// 契约测试：route_advice 注册后，parameters 必须是 provider 可接受的 JSON Schema。
// 这是缺失的门禁——坏形状只卡「出境」不卡「执行」，所以执行测试永远发现不了。
import assert from "node:assert";
const m = await import("./lib/index.js");

const registered = [];
const ctx = {
  on: () => () => {},
  tools: { register: (t) => registered.push(t) },
};
m.apply(ctx);

// 动态 import 注册是异步的，等待一轮事件循环
await new Promise((r) => setTimeout(r, 800));

assert.strictEqual(registered.length, 1, "route_advice 未注册");
const tool = registered[0];
const p = tool.parameters;

assert.strictEqual(p.type, "object", `parameters.type 必须是 "object"，实际 ${p.type}`);
assert.strictEqual(typeof p.properties, "object", "parameters.properties 必须是对象");
assert.ok(Array.isArray(p.required), "required 必须是数组");
assert.ok(p.required.includes("task"), "task 必须必填");
for (const [k, v] of Object.entries(p.properties)) {
  assert.ok(v.type, `属性 ${k} 缺少 type`);
  assert.notStrictEqual(v.required, true, `属性 ${k} 不应内联 required（应走顶层 required 数组）`);
}
console.log("CONTRACT OK:", JSON.stringify(p));
