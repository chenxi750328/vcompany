/**
 * session_inbox 端到端判据（2026-11-24，陈正飞指出我原先只钉 helper 的盲区）
 *
 * 盲区：只测 toLossless() + 映射形状 ⇒ 将来有人改 execute（新增字段/换写法）绕过 toLossless，
 *       helper 测试照样全绿，而「value is not lossless JSON」原样复发。
 * 本测试把判据钉在**工具出口**：造隔沙箱 DSH_HOME + 含「缺 tag」行的信箱 → 调真实 execute → 验返回值。
 *
 * 用例：
 *   E1 含缺 tag 行的信箱 → session_inbox 返回值必须无损 JSON（JSON 往返 == 原值）
 *   E2 返回值里不得有值为 undefined 的自有键（看 Object.keys，不看 JSON 文本——JSON 文本天生看不见 undefined）
 *   E3 unread 计数正确（未读 2 / 全读 1，includeRead 行为）
 *   E4 全字段行键集不被删（防"顺手删真字段"）
 *   N1 负例对照：手工构造修复前返回值 ⇒ 同一断言必须为 false
 *   N2 真负例：把沙箱副本映射改回修复前写法，跑**同一个工具** ⇒ 出口必须判非无损（证明判据能判红）
 *
 * 用法：node tools/dsh-session-mail/test/inbox-lossless-e2e.test.mjs   （rc=0 全过）
 */
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { isDeepStrictEqual } from "node:util";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SRC = path.resolve(HERE, "..", "lib", "index.js");
const DSH_PKGS = "/home/cx/.local/dsh-02/node_modules/@deepseek-ai";

const SID = "session-11111111-2222-4333-8444-555555555555";
let bad = 0;
const check = (name, got, want, extra = "") => {
  const ok = got === want;
  if (!ok) bad++;
  console.log(`[${ok ? "PASS" : "FAIL"}] ${name} :: 实测=${got} 期望=${want}${extra ? " " + extra : ""}`);
};

/* ── 沙箱：独立 DSH_HOME + pkg/lib 副本 + @deepseek-ai 软链 ── */
function buildSandbox() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "inbox-e2e-"));
  fs.mkdirSync(path.join(dir, "pkg", "lib"), { recursive: true });
  fs.copyFileSync(SRC, path.join(dir, "pkg", "lib", "index.js"));
  fs.writeFileSync(path.join(dir, "pkg", "package.json"),
    JSON.stringify({ name: "dsh-session-mail", type: "module", exports: "./lib/index.js" }));
  const nm = path.join(dir, "node_modules");
  fs.mkdirSync(nm, { recursive: true });
  fs.symlinkSync(DSH_PKGS, path.join(nm, "@deepseek-ai"), "dir");
  const home = path.join(dir, "dshhome");
  const mail = path.join(home, "storages", "session-mail");
  fs.mkdirSync(mail, { recursive: true });
  // 信箱：1 条缺 tag（历史 dispatch-poll 形态）、1 条全字段、1 条已读
  const rows = [
    { id: "m1", from: "dispatch-poll", ts: "2026-11-19T01:00:00Z", text: "缺 tag 的历史行" },
    { id: "m2", from: "chenzhengfei", ts: "2026-11-20T02:00:00Z", tag: "notice", text: "全字段行" },
    { id: "m3", from: "chenzhengqi", ts: "2026-11-20T03:00:00Z", text: "已读行（也缺 tag）" },
  ];
  fs.writeFileSync(path.join(mail, `${SID}.jsonl`), rows.map((r) => JSON.stringify(r)).join("\n") + "\n");
  fs.writeFileSync(path.join(mail, "read.jsonl"), JSON.stringify({ id: "m3", ts: "2026-11-20T04:00:00Z" }) + "\n");
  return { dir, home };
}

/* ── 桩 ctx：截获 tools.register 的 tool 定义 ── */
function stubCtx() {
  const tools = [];
  return {
    ctx: {
      tools: { register: (t) => tools.push(t) },
      agents: { get: () => null },
      sessions: { flush: () => {} },
      sessionController: {},
      logger: { warn: () => {}, info: () => {} },
      on: () => {},
      effect: () => {},
      setTimeout: () => 0,
      setInterval: () => 0,
    },
    tools,
  };
}

const sandbox = buildSandbox();
process.env.DSH_HOME = sandbox.home;               // DIR 在模块加载时求值，必须先设
process.env.SESSION_MAIL_BATCH_COOLDOWN_MS = "999999999";

const mod = await import(path.join(sandbox.dir, "pkg", "lib", "index.js"));
const { ctx, tools } = stubCtx();
mod.apply(ctx);
const inbox = tools.find((t) => t.name === "session_inbox");
check("工具已注册", Boolean(inbox), true);

const exec = { agent: { session: { id: SID } } };
const v = await inbox.execute({ includeRead: true }, exec);

/* E1 无损 JSON（工具出口） */
check("E1 出口返回值无损往返", isDeepStrictEqual(JSON.parse(JSON.stringify(v)), v), true);
/* E2 无 undefined 自有键 */
const undefKeys = v.messages.flatMap((m) => Object.keys(m).filter((k) => m[k] === undefined));
check("E2 无值为 undefined 的自有键", undefKeys.length === 0, true, `键=${JSON.stringify(undefKeys)}`);
/* E3 unread 计数 */
check("E3 unread 计数（3 条中 1 条已读）", v.unread, 2);
/* E4 全字段行键集不被删 */
const m2 = v.messages.find((m) => m.id === "m2");
check("E4 全字段行键集不变", Object.keys(m2).sort().join(","), "from,id,read,tag,text,ts");

/* N1 负例对照：故意用修复前写法构造同一返回值，断言必须判非无损 */
const oldStyle = { messages: v.messages.map((m) => ({ id: m.id, from: m.from, ts: m.ts, tag: undefined, text: m.text, read: m.read })), unread: v.unread };
check("N1 修复前写法判非无损", isDeepStrictEqual(JSON.parse(JSON.stringify(oldStyle)), oldStyle), false);

/* N2 真负例：把沙箱副本的映射改回修复前写法，用**同一个工具**跑同一份信箱 ⇒ 必须判非无损
   （证明 E1 的断言真能判红，不是"造个对象自证"） */
const brokenDir = fs.mkdtempSync(path.join(os.tmpdir(), "inbox-broken-"));
fs.mkdirSync(path.join(brokenDir, "pkg", "lib"), { recursive: true });
const brokenSrc = fs.readFileSync(SRC, "utf8").replace(
  "toLossless({ id: r.id, from: r.from, ts: r.ts, tag: r.tag, text: r.text, read: read.has(r.id) })",
  "({ id: r.id, from: r.from, ts: r.ts, tag: r.tag, text: r.text, read: read.has(r.id) })");
check("N2 沙箱副本确实改回旧写法", brokenSrc !== fs.readFileSync(SRC, "utf8"), true);
fs.writeFileSync(path.join(brokenDir, "pkg", "lib", "index.js"), brokenSrc);
fs.writeFileSync(path.join(brokenDir, "pkg", "package.json"),
  JSON.stringify({ name: "dsh-session-mail", type: "module", exports: "./lib/index.js" }));
fs.mkdirSync(path.join(brokenDir, "node_modules"), { recursive: true });
fs.symlinkSync(DSH_PKGS, path.join(brokenDir, "node_modules", "@deepseek-ai"), "dir");
const brokenMod = await import(path.join(brokenDir, "pkg", "lib", "index.js") + "?broken=1");
const { ctx: bctx, tools: btools } = stubCtx();
brokenMod.apply(bctx);
const brokenInbox = btools.find((t) => t.name === "session_inbox");
const bv = await brokenInbox.execute({ includeRead: true }, exec);
check("N2 旧写法经工具出口判非无损", isDeepStrictEqual(JSON.parse(JSON.stringify(bv)), bv), false);
check("N2 旧写法确实带 undefined 键", Object.keys(bv.messages[0]).includes("tag") && bv.messages[0].tag === undefined, true);
fs.rmSync(brokenDir, { recursive: true, force: true });

fs.rmSync(sandbox.dir, { recursive: true, force: true });
console.log(bad ? `\n失败 ${bad} 条` : "\n全部通过（E1~E4 + N1 手工负例 + N2 真负例）");
process.exit(bad ? 1 : 0);
