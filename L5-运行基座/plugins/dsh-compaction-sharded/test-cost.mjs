/** 分片规划与槽位占用账自测：node test-cost.mjs */
import { estimateShardCost, planShardsByTokens, planShards, defaultEstTokens } from "./plan.mjs";
let P=0,F=0;
const ok=(n,c,e="")=>c?(P++,console.log("  ✓ "+n)):(F++,console.log("  ✗ "+n+" "+e));

console.log("A. 槽位占用账（不需要分片）");
const a = estimateShardCost({ inputTokens: 86051 });
ok("片数=1", a.shards === 1, String(a.shards));
ok("无额外 prompt 开销", a.promptOverheadTokens === 0);
ok("串行上界=单次中位", a.serialUpperS === 176.9, String(a.serialUpperS));

console.log("B. 真实失败现场三档");
for (const tok of [251416, 293845, 335043]) {
  const r = estimateShardCost({ inputTokens: tok });
  console.log(`  ${tok} → 可用窗口 ${r.usable}｜片数 ${r.shards}｜额外 prompt ${r.promptOverheadTokens} tok (${r.promptOverheadPct}%)｜串行上界 ${r.serialUpperS}s`);
  ok(`${tok}: 片数 ≥ 2`, r.shards >= 2);
  ok(`${tok}: 每片不超可用窗口`, Math.ceil(tok / r.shards) <= r.usable, String(Math.ceil(tok/r.shards)));
}
const c = estimateShardCost({ inputTokens: 293845 });
ok("3 片额外 prompt = 2×(10097+2169)", c.promptOverheadTokens === 24532, String(c.promptOverheadTokens));
ok("串行上界 = 3×176.9", c.serialUpperS === 530.7, String(c.serialUpperS));
ok("最好界 < 串行上界", c.overheadOnlyS < c.serialUpperS);
ok("假设写进返回值", !!c.assumptions.upperBound && !!c.assumptions.lowerBound);

console.log("C. **按条数切 vs 按 token 切**（VP 提醒的那笔账）");
{
  const msgs = [];
  for (let i = 0; i < 397; i++) msgs.push({ role: i % 2 ? "assistant" : "user", content: [{ type: "text", text: "x".repeat(2200) }] });
  const perMsg = defaultEstTokens(msgs[0]);
  const byCount = planShards(msgs, { maxItems: 12 });
  const byToken = planShardsByTokens(msgs, { budgetTokens: 113975 });
  console.log(`  397 条 × ${perMsg} tok/条（合计 ${397*perMsg} tok）`);
  console.log(`  按 12 条/片 ⇒ ${byCount.length} 片 ⇒ 串行上界 ${(byCount.length*176.9/60).toFixed(0)} 分钟`);
  console.log(`  按 token 预算 ⇒ ${byToken.length} 片 ⇒ 串行上界 ${(byToken.length*176.9/60).toFixed(0)} 分钟`);
  ok("按条数会切出很多片（>10）", byCount.length > 10, String(byCount.length));
  // 期望值由数据算出来，不写死（写死就会像我 187/190 那次一样把"数错"藏进测试里）
  const totalTok = 397 * perMsg;
  const expectShards = Math.ceil(totalTok / 113975);
  ok(`按 token 切出 ${expectShards} 片（由总量算，非写死）`, byToken.length === expectShards,
     `实际 ${byToken.length}`);
  ok("按 token 每片不超预算", byToken.every(s => {
    let t = 0; for (let i = s.from; i < s.to; i++) t += defaultEstTokens(msgs[i]);
    return t <= 113975 + perMsg;
  }));
  ok("分片覆盖连续且不全空", byToken[0].from === 0 && byToken.at(-1).to === 397 && byToken.every(s => s.to > s.from));
}

console.log("D. 边界");
ok("0 token → 1 片", estimateShardCost({ inputTokens: 0 }).shards === 1);
ok("空消息 → 空分片", planShardsByTokens([], { budgetTokens: 100 }).length === 0);
ok("预算极小 → 每片至少 1 条前进（不死循环）", planShardsByTokens(
  [{ role: "user", content: [{ type: "text", text: "a".repeat(400) }] }], { budgetTokens: 1 }).length === 1);

console.log(`\n结果：${P} 通过 / ${F} 失败`);
process.exit(F === 0 ? 0 : 1);
