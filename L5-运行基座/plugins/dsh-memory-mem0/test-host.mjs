// 运行期测试：真跑 session/event 回调里的 turn/end 分支（静态检查覆盖不到的地方）
import assert from "node:assert";
import { existsSync, rmSync, readFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";

const LOG = "/home/cx/dptest/reports/mem0-flush.log";
if (existsSync(LOG)) rmSync(LOG);

const calls = { add: [], forget: [], fetch: [] };
globalThis.fetch = async (url, opts) => {
  calls.fetch.push({ url: String(url), body: opts?.body });
  if (String(url).includes("/v1/chat/completions")) {
    return {
      ok: true,
      async json() {
        return { choices: [{ message: { content: '[{"fact":"测试抽取到的一条事实","tags":["t"]}]' } }] };
      },
    };
  }
  return { ok: true, async text() { return "{}"; }, async json() { return {}; } };
};

const handlers = {};
const sections = [];
const tools = [];
const ctx = {
  on: (evt, fn) => { handlers[evt] = fn; },
  effect: (fn) => fn(),
  systemPrompt: { section: (s) => { sections.push(s); return () => {}; } },
  tools: { register: (t) => { tools.push(t); } },
  sessionProjections: {
    stateOf: () => ({ contextWindow: 131072, pressureTokens: 120000, surfaceTokens: 120000 }),
  },
};

const mod = await import("./lib/index.js");
mod.apply(ctx, {
  baseUrl: "http://127.0.0.1:8766",
  enablePrompt: true,
  promptOrder: 60,
  promptRecentCount: 8,
  promptMaxChars: 1600,
  refreshSeconds: 90,
  autoExtract: true,
  autoExtractMaxPerTurn: 3,
  autoExtractMinChars: 12,
  flushThresholdRatio: 0.55,
  flushSoftMarginTokens: 4000,
  flushMinIntervalMin: 30,
  flushModel: "qwen3.8:27b-16k",
  flushBaseUrl: "http://127.0.0.1:8310/v1/chat/completions",
});

assert.ok(typeof handlers["session/event"] === "function", "必须注册 session/event");
assert.strictEqual(tools.length, 15, `应注册 15 个工具（7 mem_* + 8 file_*），实际 ${tools.length}`);
assert.ok(tools.some((t) => t.name === "file_ingest"), "应有 file_ingest");
for (const n of ["mem_get", "mem_update", "file_put", "file_get", "file_list", "file_forget", "file_read", "file_write", "file_patch"]) {
  assert.ok(tools.some((t) => t.name === n), `应有 ${n}`);
}

// 每个工具都必须声明 ag_id（总裁 2026-11-03：默认接口都应该有 ag_id）
for (const t of tools) {
  const raw = t.parameters || {};
  const props = Object.keys(raw.properties ? raw.properties : raw);
  assert.ok(props.includes("ag_id"), `${t.name} 缺少 ag_id 参数（当前参数：${props.join(",")}）`);
}
// mem_create 必须支持 seat 作用域与 pinned
const rawCreate = tools.find((t) => t.name === "mem_create").parameters || {};
const createProps = Object.keys(rawCreate.properties || rawCreate);
assert.ok(createProps.includes("pinned"), "mem_create 应有 pinned");
const createScope = (rawCreate.properties || rawCreate).scope || {};
assert.match(String(createScope.description || ""), /seat/, "mem_create 的 scope 应包含 seat");
assert.ok(tools.some((t) => t.name === "mem_list"), "应有 mem_list（无需检索的上下文恢复）");
assert.ok(tools.some((t) => t.name === "mem_append"), "应有 mem_append（写自己的记忆流）");
assert.ok(!tools.some((t) => t.name.startsWith("memory_")), "旧名 memory_* 应已全部移除（未发版，不保留别名）");
assert.ok(sections.length >= 1, "应注册 systemPrompt 段");

const session = { header: { id: "session-test-1", agentPreset: "vcompany-chenxiaojiu" } };
const pick = (t) => handlers["session/event"];

// 1) 一轮对话：用户消息 + 助手消息 + turn/end
pick()(session, { type: "user/message", data: { message: { content: [{ type: "text", text: "以后架构评审必须由陈方柱出意见，不许跳过" }] } } });
pick()(session, { type: "assistant/message", data: { message: { content: [{ type: "text", text: "收到，以后按此执行" }] } } });
pick()(session, { type: "turn/end", data: { reason: { kind: "completed" } } });

// 等待后台 fire-and-forget
await new Promise((r) => setTimeout(r, 800));

// 断言：日志被写（此前 require 报错时这里必然为空）
assert.ok(existsSync(LOG), "turn/end 应写诊断日志（否则说明回调抛异常被吞）");
const log = readFileSync(LOG, "utf8");
assert.match(log, /ratio=0\.916|canFlush=true/, `日志应含压力读数，实际：${log.slice(0, 200)}`);

// 断言：flush 分支真的调用了 27B
const llm = calls.fetch.filter((c) => c.url.includes("8310"));
assert.ok(llm.length >= 1, `应调用 27B 抽取，实际 fetch=${JSON.stringify(calls.fetch.map((c) => c.url)).slice(0, 200)}`);

// 2) 冷却/增量不足：同一会话紧接着再来一轮（新增 0 token）→ 不得再调 27B
const before = calls.fetch.filter((c) => c.url.includes("8310")).length;
pick()(session, { type: "user/message", data: { message: { content: [{ type: "text", text: "再说一次：以后必须这样做" }] } } });
pick()(session, { type: "turn/end", data: { reason: { kind: "completed" } } });
await new Promise((r) => setTimeout(r, 500));
const after = calls.fetch.filter((c) => c.url.includes("8310")).length;
assert.strictEqual(after, before, `增量不足时不应再调 27B（before=${before} after=${after}）`);

// 3) cog_search 必须真的调 /recall 并把 provenance 拼进输出
const cogTool = tools.find((t) => t.name === "mem_search");
globalThis.fetch = async (url) => {
  calls.fetch.push({ url: String(url) });
  if (String(url).includes("/recall")) {
    const body = JSON.stringify({ results: [{ id: "x", text: "端口契约内容", score: 0.9, provenance: { path: "a.md", start_line: 3, end_line: 9 } }] });
    return { ok: true, async text() { return body; }, async json() { return JSON.parse(body); } };
  }
  return { ok: true, async text() { return "{}"; }, async json() { return {}; } };
};
const out = await cogTool.execute({ query: "端口契约", evidence: true }, { agent: { session: { header: { id: "session-test-1" } } } });
assert.match(String(out.text || out), /a\.md:3-9/, `evidence=true 输出应含来源行号，实际：${JSON.stringify(out)}`);

// 4) memory_current 必须真的走 /recent，且不需要查询词
const curTool = tools.find((t) => t.name === "mem_list");
globalThis.fetch = async (url) => {
  const u = String(url);
  if (u.includes("/recent")) {
    const body = JSON.stringify({ items: [{ memory: "最近一条工作记录", created_at: "2026-11-03T07:00:00Z" }] });
    return { ok: true, async text() { return body; }, async json() { return JSON.parse(body); } };
  }
  return { ok: true, async text() { return "{}"; }, async json() { return {}; } };
};
const curOut = await curTool.execute({ limit: 3 }, { agent: { session: { header: { id: "session-test-1" } } } });
assert.match(String(curOut.text || ""), /最近一条工作记录/, `mem_list 应返回最近记忆，实际：${JSON.stringify(curOut).slice(0, 120)}`);

console.log("✅ 运行期测试通过（增量护栏 + 6 工具 + evidence + memory_current）");
console.log("   日志首行:", log.split("\n")[0].slice(0, 120));
console.log("   27B 调用次数:", llm.length);
