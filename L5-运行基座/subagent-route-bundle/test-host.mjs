import fs from "node:fs";
const m = await import("/home/cx/dptest/subagent-route-bundle/lib/index.js");
const ctx = {
  on: (key, fn) => {
    fn("sess-1", { type: "request/header", data: { header: { config: { provider: "strata", model: "qwen3.8-flash-next-q2_0", maxTokens: 16384 } } } });
    fn("sess-1", { type: "request/context", data: { provider: "strata", model: "qwen3.8-flash-next-q2_0", contextWindow: 262144 } });
    fn("sess-2", { type: "subagent/descriptor", data: { label: "research", parentSessionId: "sess-1", mode: "one-shot" } });
    fn("sess-2", { type: "assistant/message", data: { usage: { inputTokens: 41580, outputTokens: 199 } } });
    return () => {};
  }
};
m.apply(ctx);
setTimeout(() => {
  const out = fs.readFileSync("/home/cx/dptest/reviews-site/data/subagent-routes.json", "utf-8");
  console.log(out);
}, 6000);
