/** 返回值契约 + 成本埋点自测（零模型零网络，用桩基类）。node test-contract.mjs */
import { makeEngine, sumUsage } from "./engine.mjs";

let pass = 0, fail = 0;
const ok = (n, c, extra = "") => { c ? (pass++, console.log(`  ✓ ${n}`)) : (fail++, console.log(`  ✗ ${n} ${extra}`)); };

const m = (role, blocks) => ({ role, content: blocks });
const msg = (text) => m("user", [{ type: "text", text }]);
const pair = (id) => [m("assistant", [{ type: "tool-call", id, name: "bash" }]), m("tool", [{ type: "tool-result", toolCallId: id, text: "x" }])];
function makeMessages(nPairs) {
  const out = [msg("目标：不要动上游只读包"), msg("继续")];
  for (let i = 0; i < nPairs; i++) out.push(...pair("t" + i));
  return out;
}

// 桩基类：按输入消息数生成五字段结构；每次调用报 usage
function makeStub({ badShard = -1, usage = { inputTokens: 10, outputTokens: 5, cacheReadTokens: 2 } } = {}) {
  return class StubBase {
    static inject = ["llm", "meter"];
    static Config = { marker: "stub-config" };
    constructor(config) { this.config = config; }
    async summarize(input) {
      this.__calls = (this.__calls || 0) + 1;
      const n = (input.messages || []).length;
      const idx = this.__calls - 1;
      if (idx === badShard) {
        return { summary: [{ type: "text", text: "抱歉我无法输出结构化 JSON" }], rawOutput: [], llmStreamCall: true,
                 provider: "p", model: "m", maxTokens: 8192, usage };
      }
      const obj = {
        open_items: [{ id: "i" + idx, text: "item" + idx }],
        decisions: [], unresolved: [], files: [],
        time_range: { from: "t" + idx, to: "t" + idx },
      };
      return { summary: [{ type: "text", text: JSON.stringify(obj) }], rawOutput: [{ type: "text", text: "raw" }],
               llmStreamCall: true, provider: "p", model: "m", maxTokens: 8192, usage, n };
    }
  };
}

function makeAgent() {
  const events = [];
  return { events, session: { id: "s-test", requestHeader: () => ({ config: { provider: "p", model: "m" } }),
                              toolHistory: () => ({ tools: [], updates: [] }),
                              append: (k, d) => events.push([k, d]) } };
}

console.log("A. 返回契约（基类 :336-343 的七个字段）");
{
  const Base = makeStub();
  const Engine = makeEngine(Base);
  const inst = new Engine({ shardBudgetTokens: 40 });
  const agent = makeAgent();
  const res = await inst.summarize({ messages: makeMessages(3), tools: [] }, agent, undefined);
  const keys = Object.keys(res).sort();
  ok("七个字段齐全", ["summary", "rawOutput", "llmStreamCall", "provider", "model", "maxTokens", "usage"]
      .every(k => k in res), keys.join(","));
  ok("llmStreamCall === true", res.llmStreamCall === true);
  ok("summary 是纯文本块数组", Array.isArray(res.summary) && res.summary.every(b => b.type === "text"));
  ok("provider/model/maxTokens 透传", res.provider === "p" && res.model === "m" && res.maxTokens === 8192);
  ok("rawOutput 是数组（基类 :637 直接用）", Array.isArray(res.rawOutput));
  const parsed = JSON.parse(res.summary[0].text);
  ok("合并产物可解析且有五个键", ["open_items","decisions","unresolved","files","time_range"].every(k => k in parsed));

  console.log("B. 成本两笔账（R-c）");
  const shards = agent.events.find(([k, d]) => k === "compaction/sharded" && d.kind === "merged")[1].shards;
  ok("usage.calls === 分片数", res.usage.calls === shards, `calls=${res.usage.calls} shards=${shards}`);
  ok("inputTokens 按片累加", res.usage.inputTokens === shards * 10, String(res.usage.inputTokens));
  ok("outputTokens 按片累加", res.usage.outputTokens === shards * 5, String(res.usage.outputTokens));
  ok("cacheReadTokens 也累加（未知字段不丢）", res.usage.cacheReadTokens === shards * 2);
  ok("merged 事件里带 cost", agent.events.some(([k, d]) => k === "compaction/sharded" && d.kind === "merged" && d.calls === shards));
}

console.log("C. 单片：行为必须与今天一致（不额外做事）");
{
  const Base = makeStub();
  const inst = new (makeEngine(Base))({ shardBudgetTokens: 1e6 });
  const agent = makeAgent();
  const res = await inst.summarize({ messages: makeMessages(1) }, agent, undefined);
  ok("单片直接走基类（调用 1 次）", inst.__calls === 1, String(inst.__calls));
  ok("单片返回基类原物（无 calls 注入）", !(res.usage && "calls" in res.usage));
  ok("单片不留 plan 之外的合并事件", agent.events.filter(([k, d]) => d.kind === "merged").length === 0);
}

console.log("D. 结构无效：留痕 + 降级，不许静默");
{
  const Base = makeStub({ badShard: 1 });
  const inst = new (makeEngine(Base))({ shardBudgetTokens: 40 });
  const agent = makeAgent();
  const res = await inst.summarize({ messages: makeMessages(3) }, agent, undefined);
  const kinds = agent.events.filter(([k]) => k === "compaction/sharded").map(([, d]) => d.kind);
  ok("记了 error(structure)", kinds.includes("error"));
  ok("记了 fallback", kinds.includes("fallback"));
  const fb = agent.events.filter(([k, d]) => d.kind === "fallback")[0][1];
  ok("fallback 事件带 wastedCalls（已花的钱不抹掉）", fb.wastedCalls >= 1, String(fb.wastedCalls));
  // 桩在非坏路径会给结果加 n 字段；降级路径必须是基类原物，故应带 n
  ok("降级返回的是基类原物（不是半成品合并）", typeof res.n === "number", "n=" + res.n);
}

console.log("E. 分片超上限：必须报错（M5 不静默降级）");
{
  const inst = new (makeEngine(makeStub()))({ shardBudgetTokens: 8, shardMaxShards: 2 });
  let threw = null;
  try { await inst.summarize({ messages: makeMessages(6) }, makeAgent(), undefined); }
  catch (e) { threw = e; }
  ok("超上限抛错", !!threw, threw ? threw.message : "没抛");
  ok("错误信息含 cap 数值", threw && /cap/.test(threw.message));
}

console.log("F. sumUsage 纯函数");
ok("空列表 → undefined", sumUsage([]) === undefined);
ok("嵌套数值递归求和", JSON.stringify(sumUsage([{ a: 1, cached: { x: 2 } }, { a: 3, cached: { x: 4 } }]))
   === JSON.stringify({ a: 4, cached: { x: 6 } }));
ok("非数值字段被忽略", sumUsage([{ a: 1, model: "m" }]).model === undefined);

console.log(`\n结果：${pass} 通过 / ${fail} 失败`);
process.exit(fail === 0 ? 0 : 1);
