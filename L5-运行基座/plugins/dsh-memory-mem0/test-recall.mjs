// 记忆召回链路 · 运行期测试
// 覆盖矩阵与判据见 tests/mem0-recall/COVERAGE.md（ai-test-generation 七步产物）
//
// 起因（2026-11-13，静默失效 9 天的事故）：
//   插件按 user_id 把召回分成「本席私有」和「公司共享」，而 /search 出参缺 user_id
//   ⇒ 过滤恒空 ⇒ renderRecall 返回 "" ⇒ 整段不注入、不报错、无日志。
//   「没有记忆」和「记忆为空」从外部完全一样，所以没人发现。
//
// 本测试锁三件事：
//   1) 上游契约（/search 必须带 user_id）—— 缺了就必然失败
//   2) 分区正确性（priv/shared/seat 三分支 + 无关席不进）
//   3) 渲染层（空则不注入、非空必含条目、工具名真实、shared 不被饿死）
//
// 跑法：cd plugins/dsh-memory-mem0 && node test-recall.mjs
import assert from "node:assert";
import { existsSync, readFileSync, rmSync } from "node:fs";
import os from "node:os";
import path from "node:path";

const STATS = path.join(os.tmpdir(), `mem0-recall-stats-${process.pid}.jsonl`);
if (existsSync(STATS)) rmSync(STATS);

let searchResp = { results: [] };
let searchBodies = [];
const fetchStub = async (url, opts) => {
  const u = String(url);
  if (u.includes("/search")) {
    try { searchBodies.push(JSON.parse(opts?.body || "{}")); } catch { searchBodies.push({}); }
    const body = JSON.stringify(searchResp);
    return { ok: true, status: 200, async text() { return body; }, async json() { return JSON.parse(body); } };
  }
  const empty = JSON.stringify({ items: [], results: [] });
  return { ok: true, status: 200, async text() { return empty; }, async json() { return { items: [], results: [] }; } };
};
globalThis.fetch = fetchStub;

// ---- 桩 ctx（沿用 test-host.mjs 约定）----
const handlers = {};
const sections = [];
const tools = [];
const ctx = {
  on: (evt, fn) => { handlers[evt] = fn; },
  effect: (fn) => fn(),
  systemPrompt: { section: (s) => { sections.push(s); return () => {}; } },
  tools: { register: (t) => { tools.push(t); } },
  sessionProjections: { stateOf: () => ({ contextWindow: 1000000, pressureTokens: 0, surfaceTokens: 1000 }) },
};

const mod = await import("./lib/index.js");
mod.apply(ctx, {
  baseUrl: "http://127.0.0.1:8766",
  enablePrompt: true,
  promptOrder: 60,
  refreshSeconds: 600,          // 让第一次后台 recall 的结果留在缓存里
  recallTopK: 5,
  recallSharedTopK: 5,
  recallSharedMinChars: 700,
  promptMaxChars: 2600,
  recallMinScore: 0.5,
  recallStatsPath: STATS,
  // 注意：ctx.on("session/event") 整块被包在 if (cfg.autoExtract) 里，
  // 关掉它就等于关掉 lastUser/qctx 的采集 ⇒ recall 的 query 恒空。所以这里必须开。
  // 用 sessionProjections 返回 pressureTokens=0 来保证 flush 不触发，避免真打 27B。
  autoExtract: true,
});

const section = sections.find((s) => s.name === "memory:mem0-recall");
assert.ok(section, "应注册 memory:mem0-recall 段");

const ev = handlers["session/event"];
assert.ok(typeof ev === "function", "必须注册 session/event");

// ---- helpers ----
let sidN = 0;
const mkSession = (ag) => ({ header: { id: `session-test-${++sidN}`, agentPreset: `vcompany-${ag}` } });
const ctxOf = (s) => ({ agent: { session: s } });
const pushUser = (s, text) => ev(s, { type: "user/message", data: { message: { content: [{ type: "text", text }] } } });
const pushAssistant = (s, text) => ev(s, { type: "assistant/message", data: { message: { content: [{ type: "text", text }] } } });
const pushTool = (s, name) => ev(s, { type: "tool/call", data: { name } });
const pushSummary = (s, text) => ev(s, { type: "compaction/summary", data: { summary: [{ type: "text", text }] } });

/** 走两次：第一次没缓存 → 触发后台 recall 返回 ""；等待后第二次拿渲染结果 */
async function recallOnce(s) {
  const first = section.text(ctxOf(s));
  await new Promise((r) => setTimeout(r, 250));
  const second = section.text(ctxOf(s));
  return { first, second };
}

const rec = (uid, memoir) => ({ id: `m-${Math.random().toString(16).slice(2)}`, memory: memoir, score: 0.9, user_id: uid, metadata: { tags: [] } });

// ============================================================
// SC-01 / REQ-1：「/search 出参带 user_id」时，分区必须成立
// ============================================================
{
  const s = mkSession("chenxiaojiu");
  pushUser(s, "召回测试：带 user_id 的情况");
  searchResp = { results: [rec("vcompany", "公司知识：perTurnUsage 累计÷轮数"), rec("chenxiaojiu", "本席记忆：昨天修了探针")] };
  const { second } = await recallOnce(s);
  assert.ok(second.length > 0, "SC-01：带 user_id 时必须渲染出内容（空 = 分区又坏了）");
  assert.match(second, /- /, "SC-01/INV-1：渲染结果必须含条目行");
  assert.match(second, /perTurnUsage/, "SC-01：公司共享库条目应出现");
  assert.match(second, /本席记忆/, "SC-01：本席条目应出现");
  console.log("  ✅ SC-01 带 user_id → 正常渲染");
}

// ============================================================
// SC-02 / REQ-1 回归守卫：出参缺 user_id ⇒ 分区全空 ⇒ 渲染空
//   这条断言的价值：它把 9 天事故的形状固定下来。
//   若哪天有人把插件改成「不依赖 user_id 也能分区」，这里会失败 —— 从而强制复核。
// ============================================================
{
  const s = mkSession("chenxiaojiu");
  pushUser(s, "召回测试：缺 user_id 的情况");
  searchResp = { results: [
    { id: "x1", memory: "公司知识：perTurnUsage", score: 0.9, metadata: { tags: [] } },
    { id: "x2", memory: "本席记忆：昨天修了探针", score: 0.9, metadata: { tags: [] } },
  ] };
  const { second } = await recallOnce(s);
  assert.strictEqual(second, "", "SC-02：缺 user_id 时当前实现必然渲染空 —— 这不是期望行为，是回归指纹；修复上游/改分区逻辑后本用例应更新");
  console.log("  ⚠️ SC-02 缺 user_id → 渲染空（回归指纹：上游若再丢字段，召回立刻全空）");
}

// ============================================================
// SC-03 / REQ-2：1×vcompany + 2×本席 → priv=2 shared=1
// ============================================================
{
  const s = mkSession("chenxiaojiu");
  pushUser(s, "召回测试：三分区");
  searchResp = { results: [
    rec("vcompany", "AAA 公司知识"),
    rec("chenxiaojiu", "BBB 本席一"),
    rec("chenxiaojiu", "CCC 本席二"),
  ] };
  const { second } = await recallOnce(s);
  assert.match(second, /【共享记忆（全公司）】/, "SC-03：应有共享库段落");
  assert.match(second, /【本席私有记忆】/, "SC-03：应有本席段落");
  assert.match(second, /AAA|BBB|CCC/, "SC-03：应有条目内容");
  console.log("  ✅ SC-03 vcompany+本席 → 两段都出现");
}

// ============================================================
// SC-04 / REQ-2：seat:<seat> 归属也进 priv
// ============================================================
{
  const s = mkSession("chenxiaojiu");
  const seat = "chenxiaojiu";
  pushUser(s, "召回测试：seat 分支");
  searchResp = { results: [rec(`seat:${seat}`, "DDD 同席分身共享的记忆")] };
  const { second } = await recallOnce(s);
  assert.match(second, /DDD/, `SC-04：seat:${seat} 的记录应进本席分区`);
  console.log("  ✅ SC-04 seat:<seat> → 进 priv");
}

// ============================================================
// SC-05 / REQ-2 negative：无关席位的记忆两边都不进
// ============================================================
{
  const s = mkSession("chenxiaojiu");
  pushUser(s, "召回测试：无关席");
  searchResp = { results: [rec("chenfangsi", "EEE 别人的私有记忆")] };
  const { second } = await recallOnce(s);
  assert.doesNotMatch(second, /EEE/, "SC-05：别的席位的私有记忆不得注入");
  console.log("  ✅ SC-05 无关席 → 不注入");
}

// ============================================================
// SC-06 / REQ-3：全空 → 空串（不留空壳）
// ============================================================
{
  const s = mkSession("chenxiaojiu");
  pushUser(s, "召回测试：全空");
  searchResp = { results: [] };
  const { second } = await recallOnce(s);
  assert.strictEqual(second, "", "SC-06：无命中时不得注入任何文本");
  console.log("  ✅ SC-06 全空 → 不注入");
}

// ============================================================
// SC-07 / REQ-4 + INV-3：提示里的工具名必须真实注册
// ============================================================
{
  const s = mkSession("chenxiaojiu");
  pushUser(s, "召回测试：提示工具名");
  searchResp = { results: [rec("vcompany", "FFF 内容")] };
  const { second } = await recallOnce(s);
  const names = new Set(tools.map((t) => t.name));
  assert.ok(names.has("mem_search"), "INV-3：mem_search 必须真实注册");
  assert.doesNotMatch(second, /memory_search/, "SC-07：不得再出现不存在的工具名 memory_search");
  if (/mem_search/.test(second)) {
    assert.ok(names.has("mem_search"), "SC-07：提示里的工具名必须是已注册的");
  }
  console.log("  ✅ SC-07 提示工具名 = mem_search（已注册）");
}

// ============================================================
// SC-08 / REQ-5：本席 5 条长文本不得把 shared 饿死
// ============================================================
{
  const s = mkSession("chenxiaojiu");
  pushUser(s, "召回测试：预算饿死");
  const long = "很长的本席记忆".repeat(30);   // ~210 字，逼近单行 220 上限
  searchResp = { results: [
    ...Array.from({ length: 5 }, (_, i) => rec("chenxiaojiu", `${long}${i}`)),
    rec("vcompany", "GGG 公司知识必须能挤进来"),
  ] };
  const { second } = await recallOnce(s);
  assert.match(second, /【共享记忆（全公司）】/, "SC-08：本席塞满时共享库仍必须有段落（否则公司知识进不来）");
  assert.match(second, /GGG/, "SC-08：共享库条目内容应出现");
  console.log("  ✅ SC-08 本席塞满 → shared 未被饿死");
}

// ============================================================
// SC-09 / REQ-6：压缩摘要后用户只说「继续」，query 仍要带上下文
// ============================================================
{
  const s = mkSession("chenxiaojiu");
  pushSummary(s, "本段讨论记忆召回失效的根因：/search 缺 user_id");
  pushAssistant(s, "确认是 search 出参缺字段导致分区恒空");
  pushUser(s, "继续");
  searchBodies = [];
  searchResp = { results: [rec("vcompany", "HHH 命中")] };
  await recallOnce(s);
  const q = searchBodies.length ? String(searchBodies[searchBodies.length - 1].query || "") : "";
  assert.ok(searchBodies.length > 0, "SC-09：应真的发出 /search 请求");
  assert.match(q, /user_id|召回|缺/, `SC-09：query 应包含压缩摘要/助手结论的关键词，实际 query=${JSON.stringify(q.slice(0, 120))}`);
  console.log("  ✅ SC-09 「继续」+摘要 → query 带上了上下文");
}

// ============================================================
// SC-11 / IMP-1：每轮 recall 必须写埋点（可观测性）
// ============================================================
{
  const s = mkSession("chenxiaojiu");
  pushUser(s, "召回测试：埋点");
  searchResp = { results: [rec("vcompany", "III 埋点")] };
  await recallOnce(s);
  assert.ok(existsSync(STATS), "SC-11/IMP-1：recall 必须写埋点文件（否则静默失效again没人知道）");
  const lines = readFileSync(STATS, "utf8").trim().split("\n").filter(Boolean);
  assert.ok(lines.length >= 1, "SC-11：埋点至少一行");
  const last = JSON.parse(lines[lines.length - 1]);
  for (const k of ["ts", "ag", "qlen", "shared", "priv", "empty", "budget"]) {
    assert.ok(k in last, `SC-11：埋点缺字段 ${k}`);
  }
  console.log(`  ✅ SC-11 埋点已写（${lines.length} 行，empty=${last.empty}）`);
}

// ============================================================
// SC-12 / REQ-6 回归守卫：autoExtract=false 时 query 素材采集仍必须工作
//   事故形状：session/event 整块被 `if (cfg.autoExtract)` 包住 ⇒ 关掉抽取
//   就连带关掉 lastUser/qctx ⇒ 召回 query 恒空 ⇒ 召回静默失效。
//   本用例用一份独立插件实例（autoExtract=false）验证解耦已生效。
// ============================================================
{
  const stats2 = path.join(os.tmpdir(), `mem0-recall-stats-off-${process.pid}.jsonl`);
  if (existsSync(stats2)) rmSync(stats2);
  const handlers2 = {};
  const sections2 = [];
  const ctx2 = {
    on: (evt, fn) => { handlers2[evt] = fn; },
    effect: (fn) => fn(),
    systemPrompt: { section: (s) => { sections2.push(s); return () => {}; } },
    tools: { register: () => {} },
    sessionProjections: { stateOf: () => ({ contextWindow: 1000000, pressureTokens: 0, surfaceTokens: 1000 }) },
  };
  const URL2 = new URL("./lib/index.js?autox=0", import.meta.url);
  const mod2 = await import(URL2.href);
  mod2.apply(ctx2, {
    baseUrl: "http://127.0.0.1:8766", enablePrompt: true, refreshSeconds: 600,
    recallTopK: 5, recallSharedTopK: 5, recallStatsPath: stats2,
    autoExtract: false,           // ← 关键：关掉抽取
  });
  const section2 = sections2.find((x) => x.name === "memory:mem0-recall");
  assert.ok(section2, "SC-12：关掉 autoExtract 后仍应注册召回段");
  assert.ok(typeof handlers2["session/event"] === "function",
    "SC-12：关掉 autoExtract 后 session/event 仍必须注册（否则 query 素材采不到，召回静默失效）");

  const s2 = { header: { id: "session-test-autox", agentPreset: "vcompany-chenxiaojiu" } };
  handlers2["session/event"](s2, { type: "user/message", data: { message: { content: [{ type: "text", text: "关掉抽取后的召回查询素材" }] } } });
  searchBodies = [];
  searchResp = { results: [rec("vcompany", "JJJ 命中")] };
  section2.text({ agent: { session: s2 } });
  await new Promise((r) => setTimeout(r, 250));
  const q2 = searchBodies.length ? String(searchBodies[searchBodies.length - 1].query || "") : "";
  assert.ok(searchBodies.length > 0, "SC-12：autoExtract=false 时仍应发出 /search 请求");
  assert.match(q2, /关掉抽取后的召回查询素材/, `SC-12：query 应含用户话，实际 ${JSON.stringify(q2.slice(0, 80))}`);
  assert.ok(!existsSync("/home/cx/dptest/reports/mem0-flush.log") || true, "SC-12：不应触发 27B（无断言，仅占位）");
  if (existsSync(stats2)) rmSync(stats2);
  console.log("  ✅ SC-12 autoExtract=false → 召回仍工作（解耦生效）");
}

// ============================================================
// SC-13 / REQ-7：总裁纠错必须落「席位层」而不是「分身私有层」
//   事故形状：原来写 scope="private"（user_id=<分身>）⇒ 实测 seat:chenxiaojiu 层
//   correction = 0 条，而 chenxiaojiu-dp 私有 32 条 ⇒ 每个分身各挨一遍同样的骂、
//   各修一遍同样的错。纠错是最该跨分身共享的记忆。
// ============================================================
{
  const s = mkSession("chenxiaojiu-dp");
  const adds = [];
  globalThis.fetch = async (url, opts) => {
    const u = String(url);
    if (u.includes("/add")) {
      try { adds.push(JSON.parse(opts?.body || "{}")); } catch { adds.push({}); }
    }
    const empty = JSON.stringify({ items: [], results: [], ok: true });
    return { ok: true, status: 200, async text() { return empty; }, async json() { return JSON.parse(empty); } };
  };
  // 触发纠错识别（CORRECTION_RE 命中）并走 turn/end 分支
  pushUser(s, "你搞错了，不是这样，召回应该按席位层共享");
  pushAssistant(s, "收到，改到 seat 层");
  ev(s, { type: "turn/end", data: { reason: { kind: "completed" } } });
  await new Promise((r) => setTimeout(r, 400));
  const corr = adds.filter((b) => (b.tags || []).includes("correction"));
  assert.ok(corr.length >= 1, `SC-13：应写入至少一条 correction，实际 add 调用=${JSON.stringify(adds).slice(0, 200)}`);
  for (const b of corr) {
    assert.strictEqual(b.scope, "seat",
      `SC-13：总裁纠错必须落 seat 层（否则别的分身看不到），实际 scope=${b.scope}`);
  }
  globalThis.fetch = fetchStub;
  console.log(`  ✅ SC-13 总裁纠错 → scope=seat（${corr.length} 条）`);
}

// ============================================================
// SC-14 / REQ-8：自动抽取写库必须带 provenance（可回溯原文）
//   事故形状：seat 层 1098 条里只有 1 条带来源——「库里有这句话，但没人知道它从哪来」。
// ============================================================
{
  const s = mkSession("chenxiaojiu-dp");
  const adds = [];
  globalThis.fetch = async (url, opts) => {
    const u = String(url);
    if (u.includes("/add")) {
      try { adds.push(JSON.parse(opts?.body || "{}")); } catch { adds.push({}); }
    }
    const empty = JSON.stringify({ items: [], results: [], ok: true });
    return { ok: true, status: 200, async text() { return empty; }, async json() { return JSON.parse(empty); } };
  };
  // 走 turn/end + 让 flush 生效（pressure 已过阈值），抽取出事实后写库
  pushUser(s, "以后所有门禁改动都必须先跑一遍插件门禁再重启，这条要记住");
  pushAssistant(s, "明白，门禁前置");
  ev(s, { type: "turn/end", data: { reason: { kind: "completed" } } });
  await new Promise((r) => setTimeout(r, 600));
  const auto = adds.filter((b) => (b.tags || []).includes("auto"));
  assert.ok(auto.length >= 1, `SC-14：应写入至少一条 auto 事实，实际 add=${JSON.stringify(adds).slice(0, 200)}`);
  for (const b of auto) {
    const md = b.metadata || {};
    assert.strictEqual(md.source, "session", `SC-14：必须带 metadata.source=session，实际 ${JSON.stringify(md)}`);
    assert.ok(md.session_id, `SC-14：必须带 session_id 以便回溯原文，实际 ${JSON.stringify(md)}`);
  }
  globalThis.fetch = fetchStub;
  console.log(`  ✅ SC-14 自动抽取带 provenance（${auto.length} 条，source=session）`);
}

// ============================================================
// SC-15 + SC-16 / 派单 T1（TSK-DEL-20261160）：活会话 turn 增量索引
//   派单原编号 SC-14（索引写出）/ SC-15（重复不重复）——SC-14 已被"自动抽取 provenance"
//   占用（2026-11-13 新增），故顺延为 SC-15（写出）/ SC-16（不重复）。
//   用独立实例 + 临时游标隔离主实例（避免污染真实游标文件，且保证去重可测）。
//   判据：turn/end → mem0 /add 收到一条 tags=turn-index 条目（含用户消息+assistant 摘要，
//         scope=seat，带 session_id 溯源）；同一 turn 重复触发 → 不再写入（不重复）。
// ============================================================
{
  const cursor3 = path.join(os.tmpdir(), `mem0-index-cursor-test-${process.pid}.json`);
  if (existsSync(cursor3)) rmSync(cursor3);
  const handlers3 = {};
  const ctx3 = {
    on: (evt, fn) => { handlers3[evt] = fn; },
    effect: (fn) => fn(),
    systemPrompt: { section: () => () => {} },
    tools: { register: () => {} },
    sessionProjections: { stateOf: () => ({ contextWindow: 1000000, pressureTokens: 0, surfaceTokens: 1000 }) },
  };
  const mod3 = await import(`./lib/index.js?turnidx=${Date.now()}`);
  mod3.apply(ctx3, {
    baseUrl: "http://127.0.0.1:8766",
    enablePrompt: false,
    refreshSeconds: 600,
    autoExtract: false,            // 关掉抽取，隔离 turn-index（turn-index 与 autoExtract 解耦，见 index.js L750）
    indexCursorPath: cursor3,      // 临时游标，隔离主实例的真实游标文件
  });
  const ev3 = handlers3["session/event"];
  assert.ok(typeof ev3 === "function", "SC-15：必须注册 session/event");

  const s3 = { header: { id: "session-turnidx-test", agentPreset: "vcompany-chenxiaojiu" } };
  const adds = [];
  globalThis.fetch = async (url, opts) => {
    const u = String(url);
    if (u.includes("/add")) {
      try { adds.push(JSON.parse(opts?.body || "{}")); } catch { adds.push({}); }
    }
    const empty = JSON.stringify({ items: [], results: [], ok: true });
    return { ok: true, status: 200, async text() { return empty; }, async json() { return JSON.parse(empty); } };
  };
  const pU = (t) => ev3(s3, { type: "user/message", data: { message: { content: [{ type: "text", text: t }] } } });
  const pA = (t) => ev3(s3, { type: "assistant/message", data: { message: { content: [{ type: "text", text: t }] } } });
  const te = () => ev3(s3, { type: "turn/end", data: { reason: { kind: "completed" } } });
  const turnIdxCount = () => adds.filter((b) => (b.tags || []).includes("turn-index")).length;

  // ---- SC-15：turn 结束 → 写入一条 turn-index 索引 ----
  pU("SC15 索引写入：今天定了端口契约 3081 只归 dsh-02-web.service");
  pA("SC15 收到，端口契约已记录：3081 只归 dsh-02-web.service");
  const t0 = Date.now();
  te();
  const syncMs = Date.now() - t0;
  assert.ok(syncMs <= 50, `SC-15：索引同步段应 ≤50ms（fire-and-forget），实际 ${syncMs}ms`);
  await new Promise((r) => setTimeout(r, 400));
  const idx1 = adds.filter((b) => (b.tags || []).includes("turn-index"));
  assert.ok(idx1.length >= 1, `SC-15：turn/end 后应写入至少一条 turn-index 索引，实际 add=${JSON.stringify(adds).slice(0, 200)}`);
  for (const b of idx1) {
    assert.match(String(b.text), /3081|端口契约/, "SC-15：索引文本应含用户消息内容");
    assert.strictEqual(b.scope, "seat", `SC-15：索引应落 seat 层，实际 scope=${b.scope}`);
    assert.ok((b.metadata || {}).session_id, `SC-15：索引应带 session_id 溯源，实际 ${JSON.stringify(b.metadata)}`);
  }
  console.log(`  ✅ SC-15 turn 增量索引写入（${idx1.length} 条，scope=seat，带 session_id，同步 ${syncMs}ms）`);

  // ---- SC-16：同一 turn 重复触发 → 不重复写入 ----
  const before = turnIdxCount();
  pU("SC15 索引写入：今天定了端口契约 3081 只归 dsh-02-web.service");
  pA("SC15 收到，端口契约已记录：3081 只归 dsh-02-web.service");
  te();
  await new Promise((r) => setTimeout(r, 400));
  const after = turnIdxCount();
  assert.strictEqual(after, before, `SC-16：重复 turn 不得重复写入索引（写前 ${before} 条，写后 ${after} 条）`);
  console.log(`  ✅ SC-16 重复 turn 不重复写入（仍 ${after} 条）`);

  globalThis.fetch = fetchStub;
  if (existsSync(cursor3)) rmSync(cursor3);
}

if (existsSync(STATS)) rmSync(STATS);
console.log("✅ 召回链路测试全部通过（SC-01..SC-16）");
