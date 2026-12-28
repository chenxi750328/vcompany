/**
 * B 模式（异常救援）机判 —— 2026-11-22 TSK-DEC-0416=B
 * 判据（VP 18:49 定，缺一不算完）：
 *   ① 本地失败（白名单内）⇒ 重试一次，provider=deepseek-compaction，且留痕带 input_hash
 *   ② truncated at the token cap ⇒ **不得重试**
 *   ③ 普通成功 ⇒ **不调用 API**（零花费）
 * 用桩 HostBasic 模拟宿主，不对真实后端发请求（零成本、可重复）。
 */
import { makeEngine, isRescuable } from "./engine.mjs";

let pass = 0, fail = 0;
const ok = (name, cond, extra = "") => {
  if (cond) { pass++; console.log(`  ✔ ${name}`); }
  else { fail++; console.log(`  ✘ ${name} ${extra}`); }
};

function makeHost(plan) {
  // plan: [{throw?:string}|{return:{usage,provider,model}}]  按调用次数取
  let i = 0;
  const calls = [];
  class HostBasic {
    static inject = [];
    static Config = {};
    constructor(config) { this.config = config || {}; }
    async summarize(input, agent, signal) {
      const step = plan[Math.min(i, plan.length - 1)];
      calls.push({ provider: this.config.summarizationProvider || "LATEST", n: ++i });
      if (step && step.throw) throw new Error(step.throw);
      return { summary: [{ type: "text", text: "OK" }], rawOutput: [], llmStreamCall: true,
               provider: this.config.summarizationProvider || "ollama", model: this.config.summarizationModel || "qwen3.8:27b-64k",
               maxTokens: 8192, usage: step?.return?.usage ?? { input: 10, output: 2 } };
    }
  }
  return { HostBasic, calls };
}

function agentStub(events, provider = "ollama", model = "qwen3.8:27b-64k") {
  return {
    session: {
      id: "session-test",
      requestHeader: () => ({ config: { provider, model } }),
      append: (kind, data) => events.push({ kind, data }),
      toolHistory: () => [],
    },
    options: {},
  };
}

const input = (n = 3) => ({ messages: Array.from({ length: n }, (_, k) => ({ role: "user", content: [{ type: "text", text: `m${k}` }] })) });

// ── ① 白名单内失败 ⇒ 重试一次，带 hash ─────────────────────────────
{
  const { HostBasic, calls } = makeHost([{ throw: "summarization ollama/qwen: context overflow (n_ctx 65536)" }, {}]);
  const Engine = makeEngine(HostBasic);
  const events = [];
  const eng = new Engine({ contextWindowTokens: 131072, shardBudgetTokens: 131072 });
  const r = await eng.summarize(input(), agentStub(events), undefined);
  const att = events.filter((e) => e.data.kind === "rescue-attempt");
  const okRow = events.filter((e) => e.data.kind === "rescue-ok");
  console.log("① 白名单内失败：");
  ok("调用两次（原后端 1 次 + 救援 1 次）", calls.length === 2, `实际 ${calls.length}`);
  ok("第二次路由到 deepseek-compaction", calls[1].provider === "deepseek-compaction", `实际 ${calls[1].provider}`);
  ok("留痕有 rescue-attempt 行", att.length === 1);
  ok("留痕带 input_hash", !!(att[0] && att[0].data.input_hash && String(att[0].data.input_hash).length === 16));
  ok("留痕带原后端与错误原文", att[0].data.orig_provider === "ollama" && /context overflow/.test(att[0].data.error));
  ok("成功行带 usage（能算钱）", okRow.length === 1 && okRow[0].data.usage && okRow[0].data.usage.input === 10);
  ok("返回了压缩结果", r && r.provider === "deepseek-compaction");
}

// ── ② truncated ⇒ 不重试 ────────────────────────────────────────
{
  const { HostBasic, calls } = makeHost([{ throw: "summarization ollama/qwen: truncated at the token cap (maxTokens=8192)" }]);
  const Engine = makeEngine(HostBasic);
  const events = [];
  const eng = new Engine({ contextWindowTokens: 131072, shardBudgetTokens: 131072 });
  let threw = null;
  try { await eng.summarize(input(), agentStub(events), undefined); } catch (e) { threw = e; }
  console.log("② truncated 失败：");
  ok("只调用一次（不重试）", calls.length === 1, `实际 ${calls.length}`);
  ok("错误原样抛出", !!threw && /truncated at the token cap/.test(threw.message));
  ok("无 rescue-ok 行", events.filter((e) => e.data.kind === "rescue-ok").length === 0);
}

// ── ③ 正常成功 ⇒ 不调 API ───────────────────────────────────────
{
  const { HostBasic, calls } = makeHost([{}]);
  const Engine = makeEngine(HostBasic);
  const events = [];
  const eng = new Engine({ contextWindowTokens: 131072, shardBudgetTokens: 131072 });
  await eng.summarize(input(), agentStub(events), undefined);
  console.log("③ 正常成功：");
  ok("只调用一次", calls.length === 1, `实际 ${calls.length}`);
  ok("未使用 deepseek-compaction", calls.every((c) => c.provider !== "deepseek-compaction"));
  ok("无 fallback 行", events.filter((e) => e.kind === "compaction/sharded" && /^rescue/.test(e.data.kind)).length === 0);
}

// ── 白名单边界（表格逐条）─────────────────────────────────────────
console.log("④ 白名单判定：");
const table = [
  ["context overflow", true], ["n_ctx 65536", true], ["too many tokens", true], ["prompt is too long", true],
  ["request timed out", true], ["ETIMEDOUT", true], ["503 Service Unavailable", true], ["502 bad gateway", true],
  ["429 too many requests", true], ["provider busy, inflight", true],
  ["truncated at the token cap (maxTokens=8192)", false], ["401 unauthorized", false], ["403 forbidden", false],
  ["unknown key", false], ["summarization produced no text summary content", false],
];
for (const [msg, want] of table) ok(`${want ? "救" : "不救"}：${msg.slice(0, 42)}`, isRescuable(msg) === want);

console.log(`\n结果：${pass} 通过 / ${fail} 失败`);
process.exit(fail === 0 ? 0 : 1);
