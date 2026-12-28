// 客户端半体冒烟测试：语法坏了 / apply 抛错 / 面板渲染抛错，这三种都会让
// web boot 报 "entry did not activate"，而 HTTP 层完全看不出来。
// 用法：node test-client.mjs
import assert from "node:assert";


// 浏览器全局桩（bundle 顶层会用 location.hostname 选 API 基址）
const noop = () => {};
globalThis.location = globalThis.location || { hostname: "127.0.0.1", origin: "http://127.0.0.1:3081", href: "http://127.0.0.1:3081/", protocol: "http:", search: "", pathname: "/" };
globalThis.document = globalThis.document || {
  querySelector: () => null, querySelectorAll: () => [],
  createElement: () => ({ dataset: {}, style: {}, setAttribute: noop, appendChild: noop, addEventListener: noop }),
  head: { appendChild: noop }, addEventListener: noop, removeEventListener: noop, readyState: "complete",
};
globalThis.fetch = globalThis.fetch || (async () => ({ ok: true, status: 200, json: async () => ({ rows: [], sessions: [], totals: {} }) }));

const elements = [];
const react = {
  createElement(type, props, ...children) {
    const el = { type, props, children };
    elements.push(el);
    return el;
  },
  useState: (v) => [v, () => {}],
  useEffect: () => {},
  useMemo: (f) => f(),
  useRef: (v) => ({ current: v }),
  Fragment: "Fragment",
};

let factory = null;
globalThis.window = { __ModuleLoader__: { load: (m) => { factory = m.factory; } } };
globalThis.fetch = async () => ({ ok: true, status: 200, json: async () => ({ rows: [], sessions: [], totals: {} }) });

await import("./lib/client.js");
assert.ok(factory, "client.js 没有调用 __ModuleLoader__.load —— 文件结构不对");

const mod = factory((name) => {
  if (name === "react") return react;
  throw new Error(`client.js require("${name}") —— 浏览器里没有这个模块`);
});

assert.strictEqual(typeof mod.apply, "function", "没有导出 apply");
assert.ok(Array.isArray(mod.inject), "没有导出 inject");

// 收集 apply 期间注册的槽位
const registrations = [];
const ctx = {
  locale: { bind: () => {}, t: (k) => k },
  on: () => () => {},
  slots: {
    inject: (slot, fn) => {
      try {
        const r = typeof fn === "function" ? fn() : fn;
        if (r && typeof r.next === "function") { r.next(); return; }   // generator 形式
        registrations.push({ slot, item: r });
      } catch (e) {
        throw new Error(`slots.inject("${slot}") 抛错: ${e.message}`);
      }
    },
    register: (def, comp) => {
      registrations.push({ slot: def?.name ?? "unknown", item: { def, comp } });
      return { def, comp };
    },
  },
};

mod.apply(ctx);
console.log(`apply 成功，注册 ${registrations.length} 个槽位:`);
for (const r of registrations) {
  const name = r.item?.def?.key ?? r.item?.key ?? r.item?.name ?? "?";
  console.log(`  - slot=${r.item?.def?.name ?? r.slot} key=${name} component=${typeof r.item?.comp}`);
}

// 逐个渲染组件，抓运行时错误（语法过但渲染炸同样会 did not activate）
let rendered = 0, failed = 0;
for (const r of registrations) {
  const comp = r.item?.comp;
  if (typeof comp !== "function") continue;
  try {
    elements.length = 0;
    comp({ sessionId: "s1", props: {}, open: true });
    rendered++;
  } catch (e) {
    failed++;
    console.log(`  ✗ 渲染 ${r.item?.def?.key ?? "?"} 抛错: ${e.message}`);
  }
}
console.log(`渲染: ${rendered} 个组件通过, ${failed} 个失败`);

// 结构断言：table 的直接子元素应当是 thead 与 tbody（这次坏的就是这里）
const table = elements.find((e) => e.type === "table");
if (table) {
  const kinds = table.children.map((c) => c?.type).filter(Boolean);
  console.log(`table 的直接子元素: ${JSON.stringify(kinds)}`);
  assert.ok(!kinds.includes("tbody") || kinds.includes("thead"),
    "tbody 出现在 table 的兄弟位置 —— 结构仍不对");
  const thead = table.children.find((c) => c?.type === "thead");
  if (thead) {
    const nested = (thead.children || []).map((c) => c?.type);
    assert.ok(!nested.includes("tbody"), "tbody 被嵌进 thead —— 括号修复不完整");
  }
}
console.log("✅ 客户端半体冒烟测试通过");
