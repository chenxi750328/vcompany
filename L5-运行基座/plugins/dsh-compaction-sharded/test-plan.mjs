/** 自测：纯逻辑，不需要 DSH / 网络 / 模型。node test-plan.mjs */
import {
  planShards, cutIsBalanced, validateShardSummary, mergeShardSummaries,
  checkMergeInvariants, layerCap, anchorsPresent, STRUCT_KEYS,
} from "./plan.mjs";

let pass = 0, fail = 0;
const ok = (name, cond, extra = "") => {
  if (cond) { pass++; console.log(`  ✓ ${name}`); }
  else { fail++; console.log(`  ✗ ${name} ${extra}`); }
};

// 构造消息：含 tool 对，且 call/result 依赖跨消息
const m = (role, blocks) => ({ role, content: blocks });
const msgs = [
  m("user", [{ type: "text", text: "目标是压缩机制改造，不要动上游只读包" }]),
  m("assistant", [{ type: "tool-call", id: "t1", name: "bash" }]),
  m("tool", [{ type: "tool-result", toolCallId: "t1", text: "...long..." }]),
  m("assistant", [{ type: "tool-call", id: "t2", name: "read" }, { type: "tool-call", id: "t3", name: "grep" }]),
  m("tool", [{ type: "tool-result", toolCallId: "t2", text: "..." }]),
  m("tool", [{ type: "tool-result", toolCallId: "t3", text: "..." }]),
  m("assistant", [{ type: "text", text: "结论" }]),
  m("user", [{ type: "text", text: "继续" }]),
  m("assistant", [{ type: "tool-call", id: "t4", name: "bash" }]),
  m("tool", [{ type: "tool-result", toolCallId: "t4", text: "..." }]),
];

console.log("A. 切点配对平衡（R-a / A5）");
ok("切在 t1 call 之后（index 2）不平衡", cutIsBalanced(msgs, 2) === false);
ok("切在 t1 result 之后（index 3）平衡", cutIsBalanced(msgs, 3) === true);
ok("切在 t2+t3 双开只关一个（index 5）不平衡", cutIsBalanced(msgs, 5) === false);
ok("切在 t3 result 之后（index 6）平衡", cutIsBalanced(msgs, 6) === true);

const shards = planShards(msgs, { maxItems: 3, minItems: 1 });
ok("分片覆盖全量且连续", shards[0].from === 0 && shards.at(-1).to === msgs.length
  && shards.every((s, i) => i === 0 || s.from === shards[i - 1].to), JSON.stringify(shards));
ok("所有非强制切点都平衡", shards.filter(s => !s.unpaired).every(s => cutIsBalanced(msgs, s.to) || s.to === msgs.length),
  JSON.stringify(shards));

console.log("B. 结构契约（M1）");
const good = { open_items: [{ id: "A" }], decisions: [], unresolved: [], files: [], time_range: { from: "x", to: "y" } };
ok("完整结构通过", validateShardSummary(good).ok === true);
ok("缺字段被判无效", validateShardSummary({ open_items: [] }).ok === false);
ok("字段类型错被判无效", validateShardSummary({ ...good, decisions: "not-array" }).ok === false);
ok("STRUCT_KEYS 是五字段", STRUCT_KEYS.length === 5, STRUCT_KEYS.join(","));

console.log("C. 合并与不变量（M2 / M4）");
const p1 = { open_items: [{ id: "A" }, { id: "B" }], decisions: [{ id: "D1" }], unresolved: [{ id: "U1" }], files: [{ id: "f1" }], time_range: { from: "10:00", to: "10:30" } };
const p2 = { open_items: [{ id: "B" }, { id: "C" }], decisions: [], unresolved: [{ id: "U2" }], files: [{ id: "f2" }], time_range: { from: "10:30", to: "11:00" } };
const merged = mergeShardSummaries([p1, p2]);
ok("open_items 取并集 A/B/C", JSON.stringify(merged.open_items.map(x => x.id).sort()) === JSON.stringify(["A", "B", "C"]));
ok("time_range 连续覆盖", merged.time_range.from === "10:00" && merged.time_range.to === "11:00");
ok("不变量通过", checkMergeInvariants(merged, [p1, p2]).length === 0, JSON.stringify(checkMergeInvariants(merged, [p2])));

const p2d = { ...p2, open_items: [{ id: "B", resolved_by: "TSK-1" }, { id: "C" }] };
const mergedD = mergeShardSummaries([p1, p2d]);
ok("显式 resolved_by 的项允许消失", !mergedD.open_items.some(x => x.id === "B"));
ok("显式 resolved 有留痕", mergedD.resolved_explicit.some(r => r.key === "B" && r.resolved_by === "TSK-1"));
ok("不变量仍通过", checkMergeInvariants(mergedD, [p1, p2d]).length === 0);

// 反例：手工构造"偷丢"——把 B 从合并结果里抹掉且不留痕
const tampered = { ...mergeShardSummaries([p1, p2]), open_items: merged.open_items.filter(x => x.id !== "B") };
ok("偷丢一条必须被不变量抓到", checkMergeInvariants(tampered, [p1, p2]).length > 0);

console.log("D. 层数上限（M5）");
ok("1 片层数 1", layerCap(1) === 1);
ok("32 片层数 ≤ 7", layerCap(32) <= 7, String(layerCap(32)));
ok("超限判定可判（4096 片）", layerCap(4096) === 13, String(layerCap(4096)));

console.log("E. 首尾锚定（M3）");
const text = "…目标：不要动上游只读包…\n…最近：继续…";
ok("锚定子串可验", anchorsPresent(text, ["不要动上游只读包", "继续"]) === true);
ok("被改写即失败", anchorsPresent("…目标：尽量别改上游…", ["不要动上游只读包"]) === false);

console.log(`\n结果：${pass} 通过 / ${fail} 失败`);
process.exit(fail === 0 ? 0 : 1);
