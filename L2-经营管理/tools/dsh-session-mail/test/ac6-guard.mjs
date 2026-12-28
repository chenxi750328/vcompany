/**
 * TSK-DEL-0457 AC6 判据（node 侧）
 *
 * 在隔离的 DSH_HOME 里 import 插件本体（不碰真实信箱），用桩 ctx 驱动：
 *   G1 幽灵 sid        → 必须拒绝并报 E_TARGET_UNRESOLVED，且信箱**零新增**（不建文件）
 *   G2 真 sid          → 必须接受（queued），信箱 +1 条
 *   G3 后台派发        → 真 sid 的消息被 followup 投出，delivered.jsonl 落行
 *   G4 死信            → 持续不可解析目标在 DEAD_AFTER 次后转 dead.jsonl 并停止重试
 *   G5 不谎报          → 幽灵 rejection 的 render 文本里不得出现「已投递」
 *   G6 回归（11-18）   → canonicalSid 仍把裸 uuid 补成 session- 前缀
 *
 * 由 tools/check-deliver-guard.py 组装临时目录后 node 执行；输出 [PASS]/[FAIL] 行。
 */
import fs from "node:fs";
import path from "node:path";
import os from "node:os";

const TMP = fs.mkdtempSync(path.join(os.tmpdir(), "smoke-mail-"));
process.env.DSH_HOME = TMP;
process.env.SESSION_MAIL_DISPATCH_MS = "40";
process.env.SESSION_MAIL_BATCH_COOLDOWN_MS = "0";
process.env.SESSION_MAIL_DEAD_AFTER = "3";

const DIR = path.join(TMP, "storages", "session-mail");
const GHOST = "session-073f3c9b-f8f0-dead-beef-000000000000";
const REAL = "session-11111111-2222-3333-4444-555555555555";
const BARE = "99999999-8888-7777-6666-555555555555";

const results = [];
const check = (id, name, ok, detail) => {
  results.push({ id, name, ok: !!ok, detail });
  console.log(`[${ok ? "PASS" : "FAIL"}] ${id} ${name} :: ${detail}`);
};
const readLines = (f) => {
  try { return fs.readFileSync(f, "utf8").split("\n").filter(Boolean); } catch { return []; }
};

const { apply, canonicalSid } = await import("./pkg/lib/index.js");

/* ── 桩宿主 ── */
const tools = {};
const delivered = [];
let failReal = false;
const warns = [];
const ctx = {
  tools: { register: (t) => { tools[t.name] = t; return t; } },
  agents: {
    get: () => undefined,                              // 强制走 sessionController 兜底
    withoutInitiator: async (fn) => fn(),
  },
  sessions: { flush: async () => {} },
  get: (n) => (n === "sessionController" ? {
    resolveAgent: async (sid) => {
      if (sid === REAL && !failReal) {
        return { agent: { session: { id: REAL }, followup: (m) => delivered.push({ sid, m }) } };
      }
      return { error: new Error(`target session "${sid}" is not running in this host`) };
    },
  } : undefined),
  logger: { info: () => {}, warn: (m) => warns.push(String(m)) },
  effect: (fn) => { const d = fn(); return Object.assign(() => {}, { dispose: d }); },
};

apply(ctx);
const send = tools.session_send;
const exec = { agent: { session: { id: "session-aaaa1111-bbbb-2222-cccc-333344445555" } } };
const runSend = async (to) => send.execute({ to, text: "hello-guard" }, exec);

/* G6：11-18 canonicalSid 回归（先跑，纯函数） */
check("G6", "canonicalSid 仍给裸 uuid 补前缀（11-18 事故修复不回滚）",
  canonicalSid(BARE) === "session-" + BARE,
  `in=${BARE} out=${canonicalSid(BARE)}`);

/* G1：幽灵 sid 必须拒绝 + 零新增 */
const rowsBefore = readLines(path.join(DIR, "delivered.jsonl")).length;
const ghostRes = await runSend(GHOST);
const ghostFile = path.join(DIR, `${GHOST}.jsonl`);
const ghostExists = fs.existsSync(ghostFile);
const ghostRows = readLines(ghostFile).length;
check("G1", "幽灵 sid 拒绝并报 E_TARGET_UNRESOLVED（信箱零新增）",
  ghostRes.code === "E_TARGET_UNRESOLVED" && ghostRes.delivered === false && !ghostExists && ghostRows === 0,
  `code=${ghostRes.code} delivered=${ghostRes.delivered} 信箱文件=${ghostExists ? "已建(错)" : "未建"} 行数=${ghostRows}`);

/* G5：拒绝时不得出现「已投递」 */
const ghostRender = send.output.render({ to: GHOST }, ghostRes).map((x) => x.text).join("");
check("G5", "拒绝渲染不含「已投递」（不谎报）",
  !ghostRender.includes("已投递") && ghostRender.includes("E_TARGET_UNRESOLVED"),
  `render=${JSON.stringify(ghostRender.slice(0, 120))}`);

/* G2：真 sid 正常入队 */
const okRes = await runSend(REAL);
const realRows = readLines(path.join(DIR, `${REAL}.jsonl`)).length;
const okRender = send.output.render({ to: REAL }, okRes).map((x) => x.text).join("");
check("G2", "真 sid 正常入队（queued，不冒充 delivered）",
  okRes.code === "" && okRes.queued === true && okRes.delivered === false && realRows === 1,
  `code=${JSON.stringify(okRes.code)} queued=${okRes.queued} delivered=${okRes.delivered} 信箱行数=${realRows} render=${JSON.stringify(okRender.slice(0, 60))}`);

const sentId = JSON.parse(fs.readFileSync(path.join(DIR, `${REAL}.jsonl`), "utf8").split("\n").filter(Boolean)[0]).id;
/* G3：后台派发真的投出去（秒级观测：≤2000ms 内 delivered.jsonl 必须出现该 id，而不是只看返回文案） */
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const t3 = Date.now();
let g3Elapsed = null;
for (let i = 0; i < 40; i++) {
  const ids = readLines(path.join(DIR, "delivered.jsonl")).map((l) => { try { return JSON.parse(l).id; } catch { return null; } });
  if (ids.includes(sentId)) { g3Elapsed = Date.now() - t3; break; }
  await wait(50);
}
if (g3Elapsed === null) g3Elapsed = Date.now() - t3;
const deliveredRows = readLines(path.join(DIR, "delivered.jsonl"));
const deliveredIds = deliveredRows.map((l) => JSON.parse(l).id);
check("G3", "后台派发把队列消息真投出去（delivered.jsonl ≤2000ms 出现该 id）",
  delivered.length >= 1 && deliveredIds.includes(sentId) && g3Elapsed !== null && g3Elapsed <= 2000,
  `followup次数=${delivered.length} delivered行=${deliveredRows.length} 命中id=${sentId.slice(0, 8)}… 耗时=${g3Elapsed}ms（≤2000ms） 正文含锚点=${JSON.stringify(String(delivered[0]?.m?.content?.[0]?.text || "").includes("hello-guard"))}`);

/* G4：死信 —— 再造一个幽灵信箱，等派发器失败 DEAD_AFTER 次 */
const ghost2 = "session-dead0000-0000-0000-0000-000000000000";
fs.mkdirSync(DIR, { recursive: true });
fs.writeFileSync(path.join(DIR, `${ghost2}.jsonl`),
  JSON.stringify({ id: "dead-msg-1", from: "session-x", to: ghost2, text: "into the void", ts: new Date().toISOString() }) + "\n");
await wait(900);
const deadRows = readLines(path.join(DIR, "dead.jsonl")).map((l) => JSON.parse(l));
const deadHit = deadRows.filter((r) => r.id === "dead-msg-1");
const n1 = deadRows.length;
await wait(500);
const n2 = readLines(path.join(DIR, "dead.jsonl")).length;
check("G4", "持续不可解析目标转死信并停止重试",
  deadHit.length === 1 && n2 === n1,
  `dead行=${n1}（命中dead-msg-1=${deadHit.length}）再等 500ms 后=${n2}（相等=已停止重试）attempts=${deadHit[0]?.attempts}`);

/* 汇总 */
const failed = results.filter((r) => !r.ok);
console.log(`\n合计 ${results.length} 项，PASS ${results.length - failed.length}，FAIL ${failed.length}`);
process.exit(failed.length ? 1 : 0);
