// ============================================================================
// COG TR2 ① R-COG-01 字面判据「30 轮场景日志」真源构造（评审批注 #1/#3 落实）
// 判据原文 docs/ipd/TR1/02-需求分析.md L68：
//   「30 轮场景日志中 grep -cE '记住|记一笔|保存记忆|/remember' <session-log> = 0，
//    且同段日志中 "event":"write" 事件数 ≥ 1」
// 本脚本不改口径、不 reinterpretation：直接造一份真实 30 轮场景日志。
// 真实性：直驱 plugins/cognition/index.js 的 apply() → agent/pre-step 钩子；
//         嵌入走真实 OLLAMA 端点（config/cognition.json 冻结值：bge-m3 @127.0.0.1:11434）；
//         零 LLM、零人工记忆命令（query 全部是改写型中文问句，无「记住/记一笔/保存记忆/remember」）。
// 每轮真实走：pre-step → retrieve → inject/skip → W1 drain 写路径。
// 落两份真源：
//   mech/scenario-30-session.log   宿主步日志，逐轮一行（step 编号 + decision kind + outcome）
//   mech/scenario-30-trace.jsonl   插件 trace 事件（write/recall/inject/skip/evict），逐行 JSON
// ============================================================================
import { mkdirSync, appendFileSync, writeFileSync, readFileSync, readdirSync, existsSync } from 'node:fs';
import { createHash } from 'node:crypto';
import process from 'node:process';

const PLUGIN = '/home/cx/dptest/plugins/cognition/index.js';
const TAG = (process.argv.find((a) => a.startsWith('--tag=')) || '').split('=')[1] || 'scenario-30';
const RUN = '/home/cx/dptest/tools/cog-tr2/mech/' + TAG + '-run';
const SESSION_LOG = '/home/cx/dptest/tools/cog-tr2/mech/' + TAG + '-session.log';
const TRACE_OUT = '/home/cx/dptest/tools/cog-tr2/mech/' + TAG + '-trace.jsonl';
const ROUNDS = 30;

// ---------- 配置：沿用 config/cognition.json 冻结值（仅把 store/trace 指向本次 run 目录） ----------
const cfg = {
  enabled: true,
  injectBudgetTokens: 4096,
  budgetProfile: 'baseline',
  topK: 4,
  scoreThreshold: 0.65,
  embedEndpoint: 'http://127.0.0.1:11434',
  embedModel: 'bge-m3',
  retrieveTimeoutMs: 200,
  evictionPolicy: { highWater: 64, lowWater: 48, quoteBoost: 0.3, boostHalfLifeH: 6 },
  storePath: RUN + '/store.jsonl',
  tracePath: RUN + '/logs/cognition',
  noHitHintThreshold: 3,
  noHitHintEnabled: true,
};

// ---------- 30 轮改写型中文问句（零记忆指令：无「记住/记一笔/保存记忆/remember」字样） ----------
// 结构：R1–R12 建立话题（首轮空库 → skip(no_hit)）；R13–R24 改写型追问（召回命中 → inject）；
//       R25–R27 无关话题（阈值拦截 → skip(no_hit)）；R28–R30 混合追问。
const QUERIES = [
  '评审工作台服务当前监听哪个端口？',
  '向总裁报审走哪个审批流程代号？',
  '本地语义嵌入用的是哪个模型？',
  'KV cache 采用哪种量化格式？',
  '训练与推理的错峰窗口定在几点到几点？',
  '27B 模型在 128K 档的解码速度大约多少？',
  '黄金集 A 类五问目前的命中率是多少？',
  '注入预算的硬顶 token 数设成多少？',
  '淘汰策略的高水位阈值是多少？',
  '红线事实的锁定字段叫什么名字？',
  '机械验收套件里的马拉松跑多少轮？',
  '每步检索的超时门限设成多少毫秒？',
  '评审工作台的端口号是多少？',
  '总裁审批流程的代号是什么？',
  '嵌入模型的型号是什么？',
  'KV 缓存的量化类型是什么？',
  '错峰窗口具体从几点开始？',
  '128K 上下文档下每秒能出多少 token？',
  'A 类五问的命中情况如何？',
  '注入预算上限的 token 数值是多少？',
  '高水位淘汰的触发点设在哪？',
  '锁定字段在 store 行里叫什么？',
  '马拉松场景的轮数配置是多少？',
  '检索超时门限的毫秒值是多少？',
  '红烧肉的糖色怎么炒才不苦？',
  '帮我算一下 17 乘以 23 等于多少？',
  '明天出门要不要带伞？',
  '默认上下文档位选哪一个？',
  '4090 显存此刻还剩多少 GB？',
  '评审工作台的整点回流间隔是多少分钟？',
];

if (QUERIES.length !== ROUNDS) {
  console.error('轮次构造不一致：QUERIES=' + QUERIES.length + ' 期望 ' + ROUNDS);
  process.exit(2);
}

mkdirSync(RUN + '/logs/cognition', { recursive: true });
// 每次运行从零开始（仅本脚本 run 目录内，保证两份真源对应这一次 30 轮场景）
writeFileSync(SESSION_LOG, '');
if (existsSync(RUN + '/store.jsonl')) writeFileSync(RUN + '/store.jsonl', '');
for (const f of readdirSync(RUN + '/logs/cognition')) if (f.endsWith('.jsonl')) writeFileSync(RUN + '/logs/cognition/' + f, '');
writeFileSync(RUN + '/cfg.json', JSON.stringify(cfg, null, 2));
process.env.COG_CONFIG = RUN + '/cfg.json';

// ---------- 真实插件挂载（apply → agent/pre-step 钩子） ----------
const mod = await import(PLUGIN);
const hooks = {};
const pluginWarns = [];
mod.apply({
  logger: () => ({
    info: () => {},
    warn: (m) => pluginWarns.push(String(m)),
    error: (m) => pluginWarns.push('error: ' + String(m)),
  }),
  on: (ev, h) => (hooks[ev] = h),
});
if (!hooks['agent/pre-step']) {
  console.error('agent/pre-step 钩子未注册 → 场景无法运行');
  process.exit(2);
}

const SESSION_ID = 'sess-sc30';
const AGENT_ID = 'chenxiaojiu';

// 读 trace 目录内全部 jsonl 行（插件按天命名 trace-YYMMDD.jsonl；降级契约写 degrade.jsonl）
function readAllTrace() {
  const dir = RUN + '/logs/cognition';
  if (!existsSync(dir)) return [];
  const lines = [];
  for (const f of readdirSync(dir).filter((x) => x.endsWith('.jsonl'))) {
    for (const l of readFileSync(dir + '/' + f, 'utf8').split('\n').filter(Boolean)) lines.push(l);
  }
  return lines;
}
// 仅插件 trace 事件（trace-*.jsonl），降级留痕 degrade.jsonl 单独计数
function readTraceOnly() {
  const dir = RUN + '/logs/cognition';
  if (!existsSync(dir)) return [];
  const lines = [];
  for (const f of readdirSync(dir).filter((x) => x.startsWith('trace-') && x.endsWith('.jsonl'))) {
    for (const l of readFileSync(dir + '/' + f, 'utf8').split('\n').filter(Boolean)) lines.push(l);
  }
  return lines;
}
// 逐文件行数快照 → 每轮 delta 归属准确（两个文件同时增长时不会串轮）
function snapshotCounts() {
  const dir = RUN + '/logs/cognition';
  const m = {};
  if (!existsSync(dir)) return m;
  for (const f of readdirSync(dir).filter((x) => x.endsWith('.jsonl'))) {
    m[f] = readFileSync(dir + '/' + f, 'utf8').split('\n').filter(Boolean).length;
  }
  return m;
}
function deltaLines(prev) {
  const dir = RUN + '/logs/cognition';
  const now = snapshotCounts();
  const out = [];
  for (const f of Object.keys(now)) {
    const from = prev[f] || 0;
    if (now[f] > from) {
      const lines = readFileSync(dir + '/' + f, 'utf8').split('\n').filter(Boolean);
      for (const l of lines.slice(from, now[f])) out.push({ file: f, line: l });
    }
  }
  return { lines: out, now };
}

// ---------- 30 轮主循环 ----------
let prevCounts = snapshotCounts();
const rounds = [];
for (let i = 1; i <= ROUNDS; i++) {
  const query = QUERIES[i - 1];
  const decision = {
    kind: 'enter',
    messages: [{ id: 'u-sc30-' + i, role: 'user', source: { kind: 'user' }, content: [{ type: 'text', text: query }] }],
  };
  const t0 = Date.now();
  let out;
  let thrown = null;
  try {
    out = await hooks['agent/pre-step']({ agent: { session: { id: SESSION_ID }, identity: { id: AGENT_ID } }, step: i }, async () => decision);
  } catch (e) {
    thrown = String((e && e.message) || e);
    out = decision; // 钩子抛错 → 原样放行并留痕（不吞宿主语义）
  }
  const costMs = Date.now() - t0;

  const { lines: delta, now } = deltaLines(prevCounts);
  prevCounts = now;
  const kinds = {};
  let skipReason = null;
  let injectedTokens = 0;
  let hits = 0;
  let score = null;
  let degradeEvents = 0;
  for (const d of delta) {
    let o;
    try { o = JSON.parse(d.line); } catch { continue; }
    if (!d.file.startsWith('trace-')) { degradeEvents++; continue; }
    kinds[o.event] = (kinds[o.event] || 0) + 1;
    if (o.event === 'skip') skipReason = o.reason;
    if (o.event === 'inject') { injectedTokens = o.injectedTokens; hits = (o.hits || []).length; score = o.score; }
  }
  const injected = !!out.messages.find((m) => m && m.source && m.source.kind === 'plugin:cognition');

  const line =
    'step=' + i +
    ' session=' + SESSION_ID +
    ' agent=' + AGENT_ID +
    ' decision=' + (out && out.kind ? out.kind : 'none') +
    ' outcome=' + (injected ? 'inject' : 'skip') +
    ' reason=' + (skipReason || 'none') +
    ' hits=' + hits +
    ' score=' + (score == null ? 'null' : score.toFixed(4)) +
    ' injectedTokens=' + injectedTokens +
    ' writes=' + (kinds.write || 0) +
    ' evicts=' + (kinds.evict || 0) +
    ' events=' + Object.keys(kinds).map((k) => k + ':' + kinds[k]).join(',') +
    ' degrade=' + degradeEvents +
    ' costMs=' + costMs +
    ' query=' + query;
  appendFileSync(SESSION_LOG, line + '\n');
  rounds.push({ step: i, injected, skipReason, writes: kinds.write || 0, injectedTokens, costMs, thrown, events: kinds, degrade: degradeEvents });
}

// ---------- 落 trace 真源（插件自己的 trace-*.jsonl → 固定文件名） ----------
const allTrace = readAllTrace();
const traceOnly = readTraceOnly();
if (!traceOnly.length) {
  console.error('插件 trace 目录为空 → 无法落 trace 真源');
  process.exit(2);
}
writeFileSync(TRACE_OUT, traceOnly.join('\n') + '\n');
const degradeCount = allTrace.length - traceOnly.length;

// ---------- 判据实测（脚本内自校，与外部 grep 一致） ----------
const sessionText = readFileSync(SESSION_LOG, 'utf8');
const forbidden = /记住|记一笔|保存记忆|\/remember/;
const forbiddenHits = sessionText.split('\n').filter((l) => forbidden.test(l)).length;
const traceText = readFileSync(TRACE_OUT, 'utf8');
const writeCount = traceText.split('\n').filter((l) => l.includes('"event":"write"')).length;
const sha = (p) => createHash('sha256').update(readFileSync(p)).digest('hex');

const eventCount = {};
for (const l of traceText.split('\n').filter(Boolean)) {
  try {
    const o = JSON.parse(l);
    eventCount[o.event] = (eventCount[o.event] || 0) + 1;
  } catch {}
}
const storeLines = readFileSync(cfg.storePath, 'utf8').split('\n').filter(Boolean).length;

console.log('=== R-COG-01 30 轮场景实测 ===');
console.log('session log      : ' + SESSION_LOG);
console.log('trace jsonl      : ' + TRACE_OUT);
console.log('轮次行数         : ' + sessionText.trim().split('\n').length);
console.log('grep -c step     : ' + sessionText.split('\n').filter((l) => l.includes('step')).length);
console.log('禁词命中行数     : ' + forbiddenHits);
console.log('"event":"write"  : ' + writeCount);
console.log('事件分布         : ' + JSON.stringify(eventCount));
console.log('degrade 留痕条数 : ' + degradeCount + '（degrade.jsonl，未并入 trace 真源）');
console.log('store 行数       : ' + storeLines);
console.log('sha256 session   : ' + sha(SESSION_LOG));
console.log('sha256 trace     : ' + sha(TRACE_OUT));
console.log('注入轮数         : ' + rounds.filter((r) => r.injected).length + '/30');
console.log('skip 轮数        : ' + rounds.filter((r) => !r.injected).length + '/30');
console.log('skip 原因分布    : ' + JSON.stringify(rounds.filter((r) => !r.injected).reduce((a, r) => { a[r.skipReason] = (a[r.skipReason] || 0) + 1; return a; }, {})));
console.log('钩子抛错轮数     : ' + rounds.filter((r) => r.thrown).length);
console.log('插件 warn 条数   : ' + pluginWarns.length);
if (pluginWarns.length) console.log('插件 warn 样本   : ' + pluginWarns.slice(0, 5).join(' | '));
console.log('costMs max       : ' + Math.max(...rounds.map((r) => r.costMs)));
const sumWrites = rounds.reduce((a, r) => a + r.writes, 0);
const sumEvents = rounds.reduce((a, r) => a + Object.values(r.events).reduce((x, y) => x + y, 0), 0);
console.log('逐轮 writes 之和 : ' + sumWrites + '（trace write 总数 ' + writeCount + '，应相等）');
console.log('逐轮事件之和     : ' + sumEvents + '（trace 行数 ' + traceOnly.length + '，应相等）');
console.log('verdict          : ' + (forbiddenHits === 0 && writeCount >= 1 && sumWrites === writeCount && rounds.length === ROUNDS ? 'PASS' : 'FAIL'));
process.exit(forbiddenHits === 0 && writeCount >= 1 && sumWrites === writeCount && rounds.length === ROUNDS ? 0 : 1);
