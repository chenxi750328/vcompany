/**
 * dsh-session-mail — 会话间持久邮箱（session-to-session durable mailbox）
 *
 * 投递用的是引擎原生原语（非自造）：
 *   ctx.sessionController.resolveAgent(sessionId)  → 按会话 id 取 agent
 *   agent.followup(createUserMessage({...}))       → 排到「下一轮」并唤醒
 *   ctx.sessions.flush(agent.session)              → 确认落盘
 * 收件人不在跑/解析失败时消息留在队列里，由后台分发器重试。
 *
 * 邮箱：<DSH_HOME>/storages/session-mail/<sessionId>.jsonl（追加写）
 * 已投递记录：storages/session-mail/delivered.jsonl（幂等）
 */
import fs from "node:fs";
import path from "node:path";
import os from "node:os";
import { randomUUID } from "node:crypto";
import { defineTool } from "@deepseek-ai/dsh-tools";
import { createUserMessage } from "@deepseek-ai/dsh-llm";

export const name = "session-mail";

/* ── GPU 互斥守卫（2026-10-07 卡死事故防线） ─────────────────────────
   事故链：session_send 唤醒 27B 绑定会话 ⇒ ollama 加载 27B ⇒ 与正在服务的
   Strata 抢同一张 24GB 卡 ⇒ 引擎 SIGABRT + 53.7GB 转储 ⇒ 会话卡死。
   既有 ExecStartPre 只守"Strata 启动前"，不守反方向；此处在投递层补半边。 */
const PROJ_CACHE = path.join(process.env.DSH_HOME || os.path.join(os.homedir(), ".dsh-02"), "storages", "session_projcache", "sessions");
const MUTEX_LEDGER = path.join(process.env.DSH_HOME || os.path.join(os.homedir(), ".dsh-02"), "storages", "session-mail", "gpu-mutex-warnings.jsonl");

function sessionTitle(sid) {
  try {
    const j = JSON.parse(fs.readFileSync(path.join(PROJ_CACHE, `session-${String(sid).replace(/^session-/, "")}.json`), "utf-8"));
    const t = ((j.record || {}).rows || {}).title;
    return (t && typeof t.val === "string") ? t.val : null;
  } catch (e) { return null; }
}

async function strataServing() {
  const ac = new AbortController();
  const t = setTimeout(() => ac.abort(), 2000);
  try {
    const res = await fetch("http://127.0.0.1:8080/health", { signal: ac.signal });
    const d = await res.json();
    return Boolean(d && d.loaded && d.service === "strata");
  } catch (e) { return false; }
  finally { clearTimeout(t); }
}

/** 需要的宿主服务：tools（注册工具）+ agents/sessions/sessionController（跨会话投递原语）。 */
export const inject = ["tools", "agents", "sessions"];

const DIR = path.join(process.env.DSH_HOME || path.join(os.homedir(), ".dsh-02"), "storages", "session-mail");
const DISPATCH_MS = Number(process.env.SESSION_MAIL_DISPATCH_MS || 1000); // 2026-11-19：合并投递窗口 5s→1s
const MAX_TEXT = 8000;

function ensureDir() { fs.mkdirSync(DIR, { recursive: true }); }
function queueFile(sid) { return path.join(DIR, `${sid}.jsonl`); }
function readJsonl(f) {
  let raw;
  try { raw = fs.readFileSync(f, "utf8"); } catch { return []; }
  // 单行损坏不能连坐整份文件：曾经一行 NUL 让 deliveredSet() 恒为空 ⇒ 每 5 秒全量重投（2026-10-18 事故）
  const out = [];
  for (const line of raw.split("\n")) {
    const s = line.trim();
    if (!s) continue;
    try { out.push(JSON.parse(s)); } catch { /* skip this one line */ }
  }
  return out;
}
function appendJsonl(f, obj) { ensureDir(); fs.appendFileSync(f, JSON.stringify(obj) + "\n"); }
function deliveredSet() {
  return new Set(readJsonl(path.join(DIR, "delivered.jsonl")).map((r) => r.id));
}
function callerSessionId(exec) {
  const s = exec?.agent?.session;
  return s?.id ?? s?.header?.id ?? s?.sessionId ?? null;
}

/**
 * 把会话 id 归一到 DSH 的权威格式 "session-<uuid>"。
 * 真源（header id / 磁盘目录 / agents 表键 / roster / dsh-rpc list）全是 "session-<uuid>"；
 * 而 agents.get() 与 persistence.stat→findLog() 都按这个带前缀的键解析。
 * 调用方（session_send 的 to）有时传裸 "<uuid>"——那种形式永远解析不到
 * （agents.get 漏、findLog 拼出 join(project, "uuid") 对不上磁盘的 "session-uuid" 目录）。
 * 本函数：裸全 uuid → 补 "session-" 前缀；已带前缀 / 短 id → 原样返回（不臆造）。
 * 2026-11-18 事故根因：delivered.jsonl 20/20 成功均为带前缀，0 条裸 uuid 成功。
 */
const BARE_UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
export function canonicalSid(raw) {
  const s = String(raw ?? "").trim();
  if (!s) return s;
  if (!/^session-/i.test(s) && BARE_UUID_RE.test(s)) return "session-" + s;
  return s;
}

/** 解析目标会话的 agent：优先 agents.get(sid)（官方 api-session-controller 内部同款），再兜底 sessionController。
 *  对 id 做归一（canonicalSid）后再解析，裸/带前缀两种写法都能命中；先试归一形、再试原形兜底。 */
async function resolveTargetAgent(ctx, sid) {
  const forms = [canonicalSid(sid)];
  if (forms[0] !== sid) forms.push(sid); // 归一失败/无变化时，原形兜底再试
  let lastErr;
  for (const f of forms) {
    const direct = ctx.agents?.get?.(f);
    if (direct) return direct;
    const sc = typeof ctx.get === "function" ? ctx.get("sessionController") : undefined;
    if (sc?.resolveAgent) {
      try {
        const r = await sc.resolveAgent(f);
        if (r && "error" in r) { lastErr = r.error; continue; }
        const a = r?.agent ?? r;
        if (a) return a;
      } catch (e) { lastErr = e; }
    }
  }
  throw lastErr ?? new Error(`target session "${sid}" is not running in this host`);
}

/**
 * 去掉值为 undefined 的自有键（2026-11-24：session_inbox 报 "value is not lossless JSON" 的根因）
 *
 * 历史信箱行可能缺 tag/to（dispatch-poll 早期写入路径未带），旧映射无条件写全 6 键
 * ⇒ 产生 `tag: undefined` 的自有属性 ⇒ DSH 的无损判据
 * `isDeepStrictEqual(JSON.parse(JSON.stringify(v)), v)` 为 false（JSON 往返丢 undefined 键）
 * ⇒ **整份 inbox 读不出来**，包括其中完全正常的绝大多数记录。
 * 修法：映射后删掉 undefined 键（缺字段就真的不出现），而不是填空字符串冒充"有值"。
 */
export function toLossless(obj) {
  const out = {};
  for (const k of Object.keys(obj)) if (obj[k] !== undefined) out[k] = obj[k];
  return out;
}

export function apply(ctx) {
  ensureDir();

  const send = async (from, to, text, tag = "mail") => {
    const cto = canonicalSid(to); // 归一到 "session-<uuid>"：信箱文件命名 + 投递解析都按权威键
    // TSK-DEL-0457 AC6：投递前**必须先解析目标会话**。
    // 原实现只 appendJsonl 就 return delivered:true —— 目标是幽灵 sid 时照样报「已投递」，
    // 消息投进虚空（2026-11-24 00:40 事故）。目标解析失败 ⇒ 抛 E_TARGET_UNRESOLVED 且**零写入**。
    let target;
    try {
      target = await resolveTargetAgent(ctx, cto);
    } catch (e) {
      const err = new Error(`E_TARGET_UNRESOLVED: 目标会话 "${cto}" 不存在或未在本 host 运行（未入队、信箱零新增）：${String(e).slice(0, 160)}`);
      err.code = "E_TARGET_UNRESOLVED";
      err.target = cto;
      throw err;
    }
    if (!target?.followup) {
      const err = new Error(`E_TARGET_UNRESOLVED: 目标会话 "${cto}" 不可投递（agent 无 followup()；未入队、信箱零新增）`);
      err.code = "E_TARGET_UNRESOLVED";
      err.target = cto;
      throw err;
    }
    const rec = {
      id: randomUUID(), from: from ?? null, to: cto, text: String(text).slice(0, MAX_TEXT),
      ts: new Date().toISOString(), tag,
    };
    appendJsonl(queueFile(cto), rec);
    // 2026-11-19 06:4x 陈小九：改「只入信箱」——后台派发器按会话合并投递（≤1s 窗口）。
    // 原实现每条消息立即 followup ⇒ 每条排一轮 turn；27B 单槽下一轮数分钟，积压时会话被塞满并行 turn。
    // 2026-11-24 TSK-DEL-0457：保留合并投递收益，但**不再谎报 delivered**——此刻只是「已入队」。
    return { message: rec, delivered: false, queued: true, code: null };
  };

  ctx.tools.register(defineTool({
    name: "session_send",
    description: "Send a durable message to another DSH session by session id. The message is queued and delivered into that session as a new turn (engine-native agent.followup). Works for any session hosted by this DSH instance; if the target is busy the message still lands (it queues into the next turn).",
    parameters: {
      to: { type: "string", required: true, description: "Target session id (see session_list)." },
      text: { type: "string", required: true, description: "Message text to deliver into that session." },
    },
    output: {
      schema: { type: "object", additionalProperties: false, properties: {
        delivered: { type: "boolean", required: true },
        queued: { type: "boolean" },
        code: { type: "string" },
        messageId: { type: "string", required: true },
        detail: { type: "string", required: true } } },
      render: (_args, value) => [{ type: "text", text: value.code
        ? `❌ ${value.code} — ${value.detail}`
        : (value.queued
            ? `⏳ 已入队（后台 ≤1s 合并投递，投递结果不在此确认） — ${value.detail}`
            : `✅ 已投递 (id ${value.messageId}) — ${value.detail}`) }],
    },
    async execute(args, exec) {
      const from = callerSessionId(exec);
      const to = String(args.to).trim();
      let text = String(args.text);
      const title = sessionTitle(to);
      if (title && /27B/i.test(title) && await strataServing()) {
        text += "\n\n⚠️【GPU 互斥警告·自动注入】Strata 正在服务（本机 24GB 卡不能同时跑 27B）。" +
                "本会话若加载 27B 会与引擎抢显存并触发 SIGABRT（2026-10-07 卡死事故）。" +
                "如需 27B 工作：先确认 Strata 空闲（curl -s 127.0.0.1:8080/health），或改用不绑 27B 的会话。";
        try {
          fs.appendFileSync(MUTEX_LEDGER, JSON.stringify({ ts: new Date().toISOString(), from, to, title, action: "warn-appended" }) + "\n");
        } catch (e) { /* 台账写失败不阻断投递 */ }
      }
      let r;
      try {
        r = await send(from, to, text);
      } catch (e) {
        // AC6：目标不存在必须**拒绝**并报 E_TARGET_UNRESOLVED，不得回报「已投递」
        const code = (e && e.code) || "E_SEND_FAILED";
        return { delivered: false, queued: false, code, messageId: "", detail: String((e && e.message) || e).slice(0, 300) };
      }
      return {
        delivered: Boolean(r.delivered),
        queued: Boolean(r.queued),
        code: "",
        messageId: r.message.id,
        detail: r.queued ? "已写入信箱，后台按会话合并投递" : "已投递（followup 入队并唤醒）",
      };
    },
    presentCall: (args) => ({ card: "generic", title: "Send session mail", kind: "other", rawInput: `${args.to}: ${String(args.text).slice(0, 120)}` }),
  }));

  ctx.tools.register(defineTool({
    name: "session_inbox",
    description: "Read the durable mailbox addressed to THIS session (messages other sessions sent you). Use it at the start of a turn to pick up coordination requests; use session_ack to mark them read.",
    parameters: {
      includeRead: { type: "boolean", description: "Also list already-read messages (default false)." },
    },
    output: {
      schema: { type: "object", additionalProperties: false, properties: { messages: { type: "array", required: true, items: { type: "object", additionalProperties: true } }, unread: { type: "number", required: true } } },
      render: (_args, value) => [{ type: "text", text: `收件箱：${value.unread} 条未读` + (value.messages.length ? "\n" + value.messages.map((m) => `- [${m.read ? "已读" : "未读"}] ${m.from ?? "?"}: ${m.text}`).join("\n") : "") }],
    },
    async execute(args, exec) {
      const raw = callerSessionId(exec);
      if (!raw) throw new Error("session_inbox requires an owning agent session");
      const cto = canonicalSid(raw);
      // 兼容历史裸 id 命名：同读归一文件 + 原形文件，按 id 去重（旧消息曾落在裸 uuid 文件里）
      const rows = [];
      const seen = new Set();
      for (const f of [queueFile(cto), queueFile(raw)]) {
        for (const r of readJsonl(f)) { if (r?.id && !seen.has(r.id)) { seen.add(r.id); rows.push(r); } }
      }
      const read = new Set(readJsonl(path.join(DIR, "read.jsonl")).map((r) => r.id));
      const msgs = rows
        .filter((r) => args.includeRead === true || !read.has(r.id))
        .map((r) => toLossless({ id: r.id, from: r.from, ts: r.ts, tag: r.tag, text: r.text, read: read.has(r.id) }));
      return { messages: msgs, unread: msgs.filter((m) => !m.read).length };
    },
    presentCall: () => ({ card: "generic", title: "Read session mailbox", kind: "other" }),
  }));

  ctx.tools.register(defineTool({
    name: "session_ack",
    description: "Mark mailbox messages as read (idempotent).",
    parameters: { ids: { type: "array", required: true, items: { type: "string" }, description: "Message ids from session_inbox." } },
    output: {
      schema: { type: "object", additionalProperties: false, properties: { acked: { type: "number", required: true } } },
      render: (_args, value) => [{ type: "text", text: `已标记 ${value.acked} 条为已读` }],
    },
    async execute(args) {
      let n = 0;
      for (const id of args.ids ?? []) { appendJsonl(path.join(DIR, "read.jsonl"), { id, ts: new Date().toISOString() }); n++; }
      return { acked: n };
    },
    presentCall: (args) => ({ card: "generic", title: "Ack session mail", kind: "other", rawInput: (args.ids ?? []).join(", ") }),
  }));

  ctx.tools.register(defineTool({
    name: "session_list",
    description: "List sessions known to this DSH instance (id + title + last activity) so you can pick a target for session_send.",
    parameters: { limit: { type: "number", description: "Max rows (default 40)." } },
    output: {
      schema: { type: "object", additionalProperties: false, properties: { sessions: { type: "array", required: true, items: { type: "object", additionalProperties: true } } } },
      render: (_args, value) => [{ type: "text", text: `已知会话 ${value.sessions.length} 个\n` + value.sessions.map((x) => `- ${x.id}${x.title ? " · " + x.title : ""}`).join("\n") }],
    },
    async execute(args) {
      const limit = Number(args.limit ?? 40);
      let rows = [];
      try {
        const sc = ctx.sessionController;
        if (sc && typeof sc.listSessions === "function") rows = await sc.listSessions();
        else if (sc && typeof sc.sessionListMetadata === "function") rows = await sc.sessionListMetadata();
      } catch (e) { ctx.logger?.warn?.(`session-mail: listSessions failed: ${String(e)}`); }
      if (!rows?.length) {
        const dir = path.join(process.env.DSH_HOME || path.join(os.homedir(), ".dsh-02"), "sessions");
        try {
          rows = fs.readdirSync(dir).slice(0, limit).map((d) => ({ id: d.replace(/^session-/, ""), title: d }));
        } catch { rows = []; }
      }
      const sessions = (rows ?? []).slice(0, limit).map((r) => ({
        id: r.id ?? r.sessionId ?? r.session?.id ?? null,
        title: r.title ?? r.name ?? null,
        updatedAt: r.updatedAt ?? r.lastActivityAt ?? null,
      }));
      return { sessions };
    },
    presentCall: () => ({ card: "generic", title: "List sessions", kind: "other" }),
  }));

  // ── 后台分发器：把未投递/待重试的消息投进目标会话（官方 followup 原语）──
  const inflight = new Set();
  // 2026-11-19：跨调用保留的冷却状态（必须在 deliverAll 外，否则每次调用重置 ⇒ 冷却失效）
  const lastDeliverAt = new Map();
  const BATCH_COOLDOWN_MS = Number(process.env.SESSION_MAIL_BATCH_COOLDOWN_MS || 90000);
  // TSK-DEL-0457：持续不可解析的目标不能永久重试（幽灵 sid 会攒出永久信箱文件）
  const deadIds = new Set(readJsonl(path.join(DIR, "dead.jsonl")).map((r) => r && r.id).filter(Boolean));
  const failStreak = new Map();
  const DEAD_AFTER = Number(process.env.SESSION_MAIL_DEAD_AFTER || 3);

  const deliverAll = async () => {
    const delivered = deliveredSet();
    let files = [];
    try {
      // 只认真正的信箱文件：<uuid>.jsonl 或 session-<uuid>.jsonl（全 uuid）。
      // 旁路文件（gpu-mutex-warnings / read / delivered / 短 id 等）不是消息来源。
      // 2026-11-18：裸 uuid 命名（历史 session_send 传裸 id 所落）也纳入重试，否则这些消息永远卡住。
      files = fs.readdirSync(DIR).filter((f) => /^(session-)?[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.jsonl$/i.test(f));
    }
    catch { return; }
    // 2026-11-19 00:4x 陈小九：批量投递 + 每会话冷却（总裁令：非 CTO/系统工程师全走本地 27B）
    // 原实现「一条消息一次 followup」⇒ 每条都排一轮 ⇒ 积压时 turn 数爆炸（"消息爆炸"）
    // 改为：按会话合并未投递消息 → 只触发 1 次 followup（=1 轮）+ 90s 冷却
    const perSid = new Map();
    for (const f of files) {
      const sid = canonicalSid(f.replace(/\.jsonl$/, ""));
      for (const rec of readJsonl(path.join(DIR, f))) {
        if (!rec || typeof rec.id !== "string" || !rec.id || typeof rec.text !== "string" || !rec.text) continue;
        if (delivered.has(rec.id) || deadIds.has(rec.id) || inflight.has(rec.id)) continue;
        if (!perSid.has(sid)) perSid.set(sid, []);
        perSid.get(sid).push(rec);
      }
    }
    for (const [sid, recs] of perSid) {
      if (Date.now() - (lastDeliverAt.get(sid) ?? 0) < BATCH_COOLDOWN_MS) continue;
      for (const r of recs) inflight.add(r.id);
      try {
        const body = recs.length === 1
          ? `【会话间消息 from ${recs[0].from ?? "unknown"}】\n${recs[0].text}`
          : `【会话间消息 · 合并 ${recs.length} 条】\n` +
            recs.map((r, i) => `--- (${i + 1}/${recs.length}) from ${r.from ?? "unknown"} ---\n${r.text}`).join("\n\n");
        const m0 = await ctx.agents.withoutInitiator(async () => {
          const agent = await resolveTargetAgent(ctx, sid);
          if (!agent?.followup) throw new Error("target session has no followup()");
          const msg = createUserMessage({
            content: [{ type: "text", text: body }],
            source: { kind: "session-mail" },
          });
          agent.followup(msg);
          if (ctx.sessions?.flush) await ctx.sessions.flush(agent.session);
          return msg;
        });
        lastDeliverAt.set(sid, Date.now());
        failStreak.delete(sid);
        for (const r of recs) {
          appendJsonl(path.join(DIR, "delivered.jsonl"), { id: r.id, to: sid, ts: new Date().toISOString(), messageId: m0?.id, batched: recs.length });
        }
        if (recs.length > 1) ctx.logger?.info?.(`session-mail: batched ${recs.length} msgs -> ${sid} (one turn)`);
      } catch (e) {
        const n = (failStreak.get(sid) ?? 0) + 1;
        failStreak.set(sid, n);
        ctx.logger?.warn?.(`session-mail: deliver to ${sid} pending (${n}/${DEAD_AFTER}): ${String(e)}`);
        if (n >= DEAD_AFTER) {
          for (const r of recs) {
            deadIds.add(r.id);
            appendJsonl(path.join(DIR, "dead.jsonl"), { id: r.id, to: sid, ts: new Date().toISOString(), attempts: n, error: String(e).slice(0, 200) });
          }
          failStreak.delete(sid);
          ctx.logger?.warn?.(`session-mail: ${recs.length} msg(s) -> ${sid} 转入死信（dead.jsonl），停止重试`);
        }
      } finally {
        for (const r of recs) inflight.delete(r.id);
      }
    }
  };

  ctx.effect(() => {
    const timer = setInterval(() => { deliverAll().catch(() => {}); }, DISPATCH_MS);
    deliverAll().catch(() => {});
    ctx.logger?.info?.(`session-mail: mailbox at ${DIR}, dispatcher every ${DISPATCH_MS} ms`);
    return () => clearInterval(timer);
  });
}

/* ── GPU 互斥【硬拦】策略（可配置：拦谁/放谁）─────────────────────────
   配置：~/.config/dsh-gpu-guard.json
     { enabled, mode: block|warn|off, only_when_strata_serving,
       block_name_patterns:[], block_sessions:[], allow_name_patterns:[], allow_sessions:[], ledger }
   allow 优先于 block；Strata 是否在服务取 gpu-state.json（enforcer 每 20s 刷新，≤60s 视为有效），
   失效时回退到 /health 直查。 */
const GUARD_CFG = path.join(os.homedir(), ".config", "dsh-gpu-guard.json");
const GPU_STATE = path.join(process.env.DSH_HOME || path.join(os.homedir(), ".dsh-02"), "storages", "gpu-state.json");

function guardPolicy() {
  try { return JSON.parse(fs.readFileSync(GUARD_CFG, "utf8")); } catch { return { enabled: false }; }
}

async function gpuServing(p) {
  try {
    const st = JSON.parse(fs.readFileSync(GPU_STATE, "utf8"));
    if (Date.now() / 1000 - (st.ts ?? 0) < 60) return Boolean(st.strata_serving);
  } catch { /* 回退直查 */ }
  return await strataServing();
}

function guardDecision(sid) {
  const p = guardPolicy();
  if (!p.enabled || p.mode === "off") return { action: "allow", p };
  const title = sessionTitle(sid) || "";
  const inList = (arr, v) => (arr || []).some((x) => String(x) === String(v));
  const reList = (arr, v) => (arr || []).some((x) => { try { return new RegExp(x, "i").test(v); } catch { return false; } });
  if (inList(p.allow_sessions, sid) || reList(p.allow_name_patterns, title)) return { action: "allow", p, why: "allow 优先" };
  if (inList(p.block_sessions, sid) || reList(p.block_name_patterns, title))
    return { action: p.mode === "block" ? "block" : "warn", p, why: "命中拦截规则", title };
  return { action: "allow", p };
}

async function deliver(to, ctx, rec) {
  // 幂等：已投递过就不重复投
  try {
    if (rec?.id && deliveredSet().has(rec.id)) return { delivered: true, messageId: null, deduped: true };
  } catch { /* ignore */ }
  try {
    const msg = await ctx.agents.withoutInitiator(async () => {
      const agent = await resolveTargetAgent(ctx, to);
      if (!agent?.followup) throw new Error("target session has no followup()");
      const m = createUserMessage({
        content: [{ type: "text", text: `【会话间消息 from ${rec?.from ?? "unknown"}】\n${rec?.text ?? ""}` }],
        source: { kind: "session-mail" },
      });
      agent.followup(m);
      if (ctx.sessions?.flush) await ctx.sessions.flush(agent.session);
      return m;
    });
    if (rec?.id) appendJsonl(path.join(DIR, "delivered.jsonl"), { id: rec.id, to, ts: new Date().toISOString(), messageId: msg?.id ?? null });
    return { delivered: true, messageId: msg?.id ?? null };
  } catch (e) {
    return { delivered: false, error: String(e).slice(0, 200) };
  }
}

/* 测试钩子（2026-10-18 质量活动）：纯函数导出供 node --test 回归，不影响插件运行时 */
export const __test__ = { readJsonl, appendJsonl, toLossless };
