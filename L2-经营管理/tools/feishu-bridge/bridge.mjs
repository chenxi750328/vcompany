/**
 * feishu-bridge v2 —— 飞书 DM → 按【AGENT 名字】路由到 DSH 会话（经 session-mail 信箱）
 *
 * 名字来源：<DSH_HOME>/storages/session_projcache/sessions/*.json 的 record.rows.title.val
 *           （GUI 里显示的会话标题，例如 "陈小九-DP"、"陈小九-QWFN1004"）
 *
 * 路由规则（支持群聊语义：一条消息可点名多个 agent）：
 *   1) 文本里任意位置出现 @<名字>   → 投给所有被点名的会话（最长名字优先匹配）
 *   2) 文本以  <名字>: / <名字>： / <名字>␣  开头 → 投给该会话
 *   3) 都没点名 → 投给默认会话（FEISHU_DEFAULT_ALIAS，默认 "陈小九-DP"）
 *   4) 控制指令：#list / #agents 回名字清单；#help 回用法
 *
 * 用法：
 *   node bridge.mjs                      # 起长连接（服务用）
 *   node bridge.mjs --route "qw: hi"     # 只打印路由判定（调试，不连飞书）
 *   node bridge.mjs --agents             # 打印当前解析到的 名字→会话 映射
 */
import fs from "node:fs";
import path from "node:path";
import { randomUUID } from "node:crypto";
import * as lark from "@larksuiteoapi/node-sdk";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";

const CREDS_PATH = process.env.FEISHU_CREDS || "/home/cx/.config/feishu-bridge/creds.json";
const DSH_HOME = process.env.DSH_HOME || "/home/cx/.dsh-02";
const PROJCACHE = path.join(DSH_HOME, "storages", "session_projcache", "sessions");
const MAILBOX = path.join(DSH_HOME, "storages", "session-mail");
// 默认投递目标（按序尝试；前一个"不通"才回落下一个）：QW 优先，DP 兜底
const DEFAULT_ALIASES = (process.env.FEISHU_DEFAULT_ALIASES || "陈小九-QWFN,陈小九-DP")
  .split(",").map((s) => s.trim()).filter(Boolean);
const DEFAULT_ALIAS = DEFAULT_ALIASES[0];
const FALLBACK_SID = process.env.FEISHU_TARGET_SESSION || "session-cf600dc4-5161-4f58-baf0-a7d367b445e8";
const ACK = (process.env.FEISHU_ACK ?? "1") !== "0";
const LOG = "/home/cx/dptest/reports/feishu-bridge.log";
const SEEN_FILE = path.join(MAILBOX, ".feishu-bridge-seen.json");
const SENT_LEDGER = "/home/cx/dptest/reports/sent-messages.jsonl";
let sentIds = new Set();
try {
  sentIds = new Set(fs.readFileSync(SENT_LEDGER, "utf8").split("\n").filter(Boolean)
    .map((l) => { try { return JSON.parse(l).message_id; } catch { return null; } }).filter(Boolean));
} catch { /* 台账不存在 ⇒ 空集 */ }
setInterval(() => {
  try {
    sentIds = new Set(fs.readFileSync(SENT_LEDGER, "utf8").split("\n").filter(Boolean)
      .map((l) => { try { return JSON.parse(l).message_id; } catch { return null; } }).filter(Boolean));
  } catch { /* ignore */ }
}, 30000);

const creds = JSON.parse(fs.readFileSync(CREDS_PATH, "utf8"));
const ALLOW = new Set([creds.defaultOpenId].filter(Boolean));
/** 换应用后 old-app 的 open_id 失效（飞书 open_id 按应用隔离）⇒ 允许"首条 DM 自动认主" */
function learnOwner(openId) {
  try {
    const d = JSON.parse(fs.readFileSync(CREDS_PATH, "utf8"));
    if (d.defaultOpenId === openId) return;
    d.defaultOpenId = openId;
    d.allowLearn = false;
    fs.writeFileSync(CREDS_PATH, JSON.stringify(d, null, 2), { mode: 0o600 });
    creds.defaultOpenId = openId;
    ALLOW.clear();
    ALLOW.add(openId);
    log(`已自动认主: defaultOpenId=${openId}（写回 creds.json）`);
  } catch (e) { log(`认主写回失败: ${e}`); }
}

fs.mkdirSync(MAILBOX, { recursive: true });
fs.mkdirSync(path.dirname(LOG), { recursive: true });

function log(msg) {
  const line = `[${new Date().toISOString()}] ${msg}\n`;
  fs.appendFileSync(LOG, line);
  process.stdout.write(line);
}

// ── AGENT 名 → 会话 id（30s 刷新；同名取较新更新的那个）──────────────────
// 只认"像 AGENT 名字"的标题：无空白 + 含连字符（如 陈小九-DP / 陈小九-QWFN1004）。
// 原因是 DSH 会用首条 prompt 自动给会话起名，那类标题（含空格/长句）必须排除。
const AGENT_NAME_RE = /^[^\s]{2,40}$/;
const CUSTOM_ALIASES = (() => {
  try { return JSON.parse(fs.readFileSync("/home/cx/.config/feishu-bridge/aliases.json", "utf8")); }
  catch { return {}; }
})();
let agents = new Map(); // lowercase name -> { name, sid, mtime }
let agentsAt = 0;
function loadAgents(force = false) {
  if (!force && agents.size && Date.now() - agentsAt < 30_000) return agents;
  const map = new Map();
  let files = [];
  try { files = fs.readdirSync(PROJCACHE).filter((f) => f.endsWith(".json")); } catch { /* ignore */ }
  for (const f of files) {
    const sid = f.replace(/\.json$/, "");
    const p = path.join(PROJCACHE, f);
    try {
      const d = JSON.parse(fs.readFileSync(p, "utf8"));
      const title = d?.record?.rows?.title?.val;
      if (typeof title !== "string") continue;
      const t = title.trim();
      if (!AGENT_NAME_RE.test(t) || !t.includes("-")) continue; // 排除 prompt 型标题
      const key = t.toLowerCase();
      const mtime = fs.statSync(p).mtimeMs;
      const prev = map.get(key);
      if (!prev || mtime > prev.mtime) map.set(key, { name: t, sid, mtime });
    } catch { /* 跳过坏文件 */ }
  }
  // 短别名：取连字符后的最后一段（唯一时有效），例如 @DP / @QWFN1004
  for (const a of [...map.values()]) {
    const tail = a.name.split("-").pop().trim().toLowerCase();
    if (tail.length >= 2 && !map.has(tail)) {
      const dup = [...map.values()].filter((v) => v.name.toLowerCase().endsWith("-" + tail));
      if (dup.length === 1) map.set(tail, { ...a, name: a.name });
    }
  }
  // 自定义别名（/home/cx/.config/feishu-bridge/aliases.json: {"qw1004":"陈小九-QWFN1004"}）
  for (const [alias, full] of Object.entries(CUSTOM_ALIASES || {})) {
    const hit = map.get(String(full).toLowerCase());
    if (hit) map.set(String(alias).toLowerCase(), { ...hit, name: hit.name });
  }

  // ── 二级索引：AGENT（第一个连字符之前的前缀）→ 它的所有【分身会话】──
  // 例：陈小九-DP / 陈小九-QWFN1004 都属于 AGENT「陈小九」
  const groups = new Map(); // lowercase agent -> [{name, sid, mtime}]
  for (const [, v] of [...map.entries()]) {
    if (!v.name.includes("-")) continue;
    const agent = v.name.split("-")[0].trim().toLowerCase();
    if (agent.length < 2) continue;
    const arr = groups.get(agent) ?? [];
    if (!arr.some((x) => x.sid === v.sid)) arr.push({ name: v.name, sid: v.sid, mtime: v.mtime ?? 0 });
    groups.set(agent, arr);
  }
  groupIndex = groups;
  agents = map;
  agentsAt = Date.now();
  return agents;
}
let groupIndex = new Map();

/** 解析 AGENT 级（或"某 AGENT 的全部分身"）目标 */
function resolveGroup(agentKey, broadcast) {
  const arr = [...(groupIndex.get(String(agentKey).toLowerCase()) ?? [])].sort((a, b) => b.mtime - a.mtime);
  if (!arr.length) return [];
  return broadcast ? arr : [arr[0]]; // 默认：最近活跃的那个分身
}

/** 名字归一化：去掉 @、空白、连字符、全角标点、@_user_N 占位符，转小写 */
function normName(s) {
  return String(s ?? "").toLowerCase()
    .replace(/@_user_\d+/g, "")
    .replace(/[@\s\-_.·:：,，、]/g, "")
    .replace(/[（）()【】\[\]]/g, "");
}

let normIndex = new Map();

/** 由会话标题生成"全名模式"：陈小九-DP → /陈小九\s*[-_·]?\s*DP/（兼容"陈小九 dp"/"陈小九dp"） */
function namePatterns(name) {
  const esc = (s) => String(s).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const parts = String(name).split("-").map(esc);
  if (parts.length === 1) return [new RegExp(parts[0], "i")];
  return [new RegExp(parts.join("\\s*[-_·\\s]\\s*"), "i"), new RegExp(parts.join(""), "i")];
}
function nameMatches(name, text) { return namePatterns(name).some((re) => re.test(text)); }

/** 归一化索引：全名（陈小九dp）+ 后缀短名（dp）+ AGENT 前缀（陈小九，多分身时用默认分身） */
function buildNormIndex() {
  const idx = new Map();
  const put = (k, a) => {
    if (!k) return;
    if (!idx.has(k)) idx.set(k, []);
    if (!idx.get(k).some((x) => x.sid === a.sid)) idx.get(k).push(a);
  };
  for (const a of agents.values()) {
    const full = normName(a.name);
    put(full, a);
    const parts = String(a.name).split("-");
    if (parts.length >= 2) {
      const suffix = normName(parts.slice(1).join(""));
      put(suffix, a);                       // "dp" / "qwfn" / "qw27b1001"
      put(normName(parts[0]) + suffix, a);  // "陈小九dp"
      put(normName(parts[0]), a);           // "陈小九"（可能多分身）
    }
  }
  return idx;
}

function findByAlias(alias) {
  const key = normName(alias);
  if (!key) return null;
  if (!normIndex.size) normIndex = buildNormIndex();
  const hits = (normIndex.get(key) ?? []).filter((v) => v && v.sid);
  if (hits.length === 1) return hits[0];
  if (hits.length > 1) {
    // AGENT 级多分身：只认【默认分身】，绝不猜"最近活跃"（2026-10-07 事故根因）
    for (const dflt of DEFAULT_ALIASES) {
      const hit = hits.find((h) => h.name === dflt);
      if (hit) return hit;
    }
    return null;
  }
  if (key.length < 3) return null;
  const pref = [...normIndex.entries()].filter(([k2]) => k2.startsWith(key)).flatMap(([, v]) => v);
  const uniq = [...new Map(pref.map((v) => [v.sid, v])).values()];
  return uniq.length === 1 ? uniq[0] : null;
}

/** 解析一条消息 → { targets:[{name,sid}], body, why } */
function route(rawText) {
  loadAgents();
    const text = String(rawText ?? "").replace(/@_user_\d+/g, " ");
  const targets = new Map(); // sid -> {name, sid}
  const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const groupKeys = [...groupIndex.keys()].sort((a, b) => b.length - a.length);
  let rest = text;

  // 层级 0：@全体 / @所有人 / @all / @everyone → 所有会话（按配置排除；默认排除 27B 会话以防显存冲突）
  const ALL_BROADCAST = /@\s*(全体|所有人|all|everyone)/i;
  if (ALL_BROADCAST.test(rest)) {
    const EXCLUDE = (process.env.FEISHU_BROADCAST_EXCLUDE || "27B").split(",").map((s) => s.trim()).filter(Boolean);
    const picked = [...agents.values()].filter((a) => !EXCLUDE.some((x) => new RegExp(x, "i").test(a.name)));
    for (const a of picked) targets.set(a.sid, a);
    rest = rest.replace(ALL_BROADCAST, " ");
    if (targets.size) return { targets: [...targets.values()], body: rest.replace(/\s+/g, " ").trim(), why: `@全体(${picked.length}个，排除 ${EXCLUDE.join("/")})` };
  }

  // 层级 A（最明确）：@AGENT* / @AGENT+ → 该 AGENT 的【全部分身】一起收（广播）
  for (const key of groupKeys) {
    const re = new RegExp(`@\\s*${esc(key)}\\s*[*+]`, "gi");
    if (re.test(rest)) {
      for (const t of resolveGroup(key, true)) targets.set(t.sid, t);
      rest = rest.replace(re, " ");
    }
  }
  // 层级 B：@会话（全名 / 后缀短名 / 自定义别名）→ 精确到某个分身会话
  for (const [key, a] of [...agents.entries()].sort((x, y) => y[0].length - x[0].length)) {
    const re = new RegExp(`@\\s*${esc(key)}`, "gi");
    if (re.test(rest)) { targets.set(a.sid, a); rest = rest.replace(re, " "); }
  }
  // 层级 C：@AGENT → 该 AGENT 的【最近活跃分身】（一条消息不打扰所有分身）
  for (const key of groupKeys) {
    const re = new RegExp(`@\\s*${esc(key)}`, "gi");
    if (re.test(rest)) {
      for (const t of resolveGroup(key, false)) targets.set(t.sid, t);
      rest = rest.replace(re, " ");
    }
  }
  if (targets.size) {
    const list = [...targets.values()];
    const why = list.length > 1 ? "多目标(群发)" : "@点名";
    return { targets: list, body: rest.replace(/\s+/g, " ").trim(), why };
  }

  // 规则 2：行首点名 "名字: 内容" / "名字：内容" / "名字 内容"（支持 AGENT 级）
  const leading = (tok, next) => {
    const two = next ? findByAlias(tok + next) : null;   // "陈小九"+"DP" → 陈小九-DP
    if (two) return [two];
    const a = findByAlias(tok);
    if (a) return [a];
    return [];                      // 不猜"最近活跃分身"（2026-10-07 事故根因）
  };
  const m = /^\s*([^\s:：,，]{2,40})\s*[:：,，]?\s+([\s\S]*)$/.exec(text);
  if (m) { const ts = leading(m[1], (m[2] ?? "").split(/[\s:：,，]+/)[0]); if (ts.length) return { targets: ts, body: (m[2] ?? "").trim(), why: "行首点名" }; }
  const m2 = /^\s*([^\s:：,，]{2,40})\s*[:：,，]\s*([\s\S]*)$/.exec(text);
  if (m2) { const ts = leading(m2[1], (m2[2] ?? "").split(/[\s:：,，]+/)[0]); if (ts.length) return { targets: ts, body: (m2[2] ?? "").trim(), why: "行首点名(冒号)" }; }

  // 规则 2c：文中点名 —— 全名（兼容 "陈小九 dp" / "陈小九dp" / "陈小九-DP"）唯一命中即投它
  {
    const hit = new Map();
    for (const a of agents.values()) {
      if (nameMatches(a.name, text)) hit.set(a.sid, a);
    }
    if (hit.size === 1) {
      const only = [...hit.values()][0];
      return { targets: [only], body: text.replace(namePatterns(only.name)[0], " ").trim(), why: "文中点名" };
    }
    if (hit.size > 1) {
      return { targets: [...hit.values()], body: text, why: "文中多目标" };
    }
  }

  // 规则 3：默认会话
  const def = pickDefault();
  return { targets: [def], body: text.trim(), why: "默认会话" };
}

// 投递到会话时附"如何回飞书"的一句话（否则 AG 的回答只留在自己会话里，总裁看不到）
const CTX_DIR = "/home/cx/dptest/reports/im-context";
function writeImContext(toSid, chatId, messageId) {
  try {
    fs.mkdirSync(CTX_DIR, { recursive: true });
    fs.writeFileSync(`${CTX_DIR}/${toSid}.json`,
      JSON.stringify({ chat_id: chatId || "", message_id: messageId || "", ts: Date.now() / 1000 }));
  } catch { /* ignore */ }
}

const PUBLISH_HINT = "\n\n—— 回复方式（重要）：你的回答请用 shell 发到飞书，否则总裁看不到：\n"
  + "  python3 /home/cx/dptest/tools/feishu-bridge/reply-im.py \"<你的回答>\"   # 自动回到本次 IM 原渠道（推荐）\n"
  + "  python3 /home/cx/dptest/tools/feishu-bridge/group-send.py \"<你的回答>\" # 或发协作群";

function deliver(toSid, text, from, extra = {}) {
  const rec = {
    id: randomUUID(), from: `feishu:${from}`, to: toSid,
    text: String(text).slice(0, 8000) + (String(extra.via ?? "").startsWith("IM") ? PUBLISH_HINT : ""), ts: new Date().toISOString(), tag: "im", ...extra,
  };
  fs.appendFileSync(path.join(MAILBOX, `${toSid}.jsonl`), JSON.stringify(rec) + "\n");
  return rec;
}

/** 默认目标投递：QW 优先；写入信箱后等回执（delivered.jsonl），逾期未投递 ⇒ 判定不通 ⇒ 改投下一个（DP）
 *  回执是插件写的真源，避免"以为发了其实没通"。 */
/** 默认目标投递：
 *  ① 目标会话不存在（无法 resolve）⇒ 立即换下一个（这才是"不通"）
 *  ② 目标存在 ⇒ 投递；**排队/未处理不算不通**，只在 30 分钟仍无投递回执时才升级到下一个（stuck 判定）
 */
/** 会话是否存在于 DSH 会话库（= 插件能否 resolve ⇒ "可投递"的真判据）
 *  注意：**"已入队但尚未处理"不算不通** —— followup 只是排队，忙会话也能投递成功。 */
function sessionExists(sid) {
  if (!sid) return false;
  try { return fs.existsSync(`/home/cx/.dsh-02/storages/session_projcache/sessions/${sid}.json`); } catch { return false; }
}

async function sendWithFallback(text, from, extra = {}) {
  const CTX = { chatId: extra.chatId ?? "", messageId: extra.messageId ?? "" };
  const tried = [];
  for (let i = 0; i < DEFAULT_ALIASES.length; i++) {
    const t = findByAlias(DEFAULT_ALIASES[i]);
    if (!t) { tried.push(`${DEFAULT_ALIASES[i]}(名字不存在)`); continue; }
    if (!sessionExists(t.sid)) { tried.push(`${t.name}(会话不存在)`); continue; }   // 真·不通
    writeImContext(t.sid, CTX.chatId, CTX.messageId);      // 供 AG 一键回到原 IM 渠道
    const rec = deliver(t.sid, text, from, { ...extra, routeTry: i + 1 });
    tried.push(`${t.name}(已入队)`);
    if (i < DEFAULT_ALIASES.length - 1) armEscalation(rec.id, t.sid, t.name, text, from, extra, DEFAULT_ALIASES[i + 1]);
    return { targets: [t], rec, tried };
  }
  return { targets: [], rec: null, tried };
}

/** 30 分钟仍未出现在 delivered.jsonl ⇒ 判定"卡住"（不是忙），把副本升级给下一个目标 */
function armEscalation(recId, sid, name, text, from, extra, nextAlias) {
  const PENDING = "/home/cx/dptest/reports/route-pending.jsonl";
  try {
    fs.appendFileSync(PENDING, JSON.stringify({ recId, sid, name, nextAlias, text: text.slice(0, 4000), from,
                                                ts: new Date().toISOString(), dueAt: Date.now() + 30 * 60 * 1000 }) + "\n");
  } catch { /* ignore */ }
}

/** 每 5 分钟检查一次待升级队列 */
async function escalationTick() {
  const PENDING = "/home/cx/dptest/reports/route-pending.jsonl";
  let rows = [];
  try { rows = fs.readFileSync(PENDING, "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l)); } catch { return; }
  const keep = [];
  let deliveredSet = "";
  try { deliveredSet = fs.readFileSync("/home/cx/.dsh-02/storages/session-mail/delivered.jsonl", "utf8"); } catch { /* ignore */ }
  for (const r of rows) {
    if (deliveredSet.includes(r.recId)) continue;               // 已投递（可能只是排队）⇒ 不升级
    if (Date.now() < r.dueAt) { keep.push(r); continue; }
    const t = findByAlias(r.nextAlias);
    if (t && sessionExists(t.sid)) {
      deliver(t.sid, `【主目标 30 分钟未投递，升级】\n${r.text}`, r.from, { via: "路由升级" });
      log(`路由升级：${r.name} 30 分钟未投递 → ${t.name}`);
    }
  }
  try { fs.writeFileSync(PENDING, keep.map((r) => JSON.stringify(r)).join("\n") + (keep.length ? "\n" : "")); } catch { /* ignore */ }
}

// ── 出站（自建直发，不经过 openclaw）────────────────────────────────
let tokCache = { token: null, exp: 0 };
async function tenantToken() {
  if (tokCache.token && Date.now() < tokCache.exp) return tokCache.token;
  const r = await fetch("https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ app_id: creds.appId, app_secret: creds.appSecret }),
  });
  const j = await r.json();
  if (j.code !== 0) throw new Error(`token failed: ${JSON.stringify(j)}`);
  tokCache = { token: j.tenant_access_token, exp: Date.now() + (j.expire - 120) * 1000 };
  return tokCache.token;
}
async function feishuSend(text, receiveId) {
  try {
    const token = await tenantToken();
    const r = await fetch("https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=open_id", {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      body: JSON.stringify({ receive_id: receiveId || creds.defaultOpenId, msg_type: "text", content: JSON.stringify({ text }) }),
    });
    const j = await r.json();
    if (j.code !== 0) log(`回信失败: ${JSON.stringify(j).slice(0, 200)}`);
    return j;
  } catch (e) { log(`回信异常: ${e}`); return null; }
}

/** 发交互式卡片：按钮点一下会以 card.action.trigger 事件回到本进程 */
async function feishuSendCard(cardObj, receiveId) {
  try {
    const token = await tenantToken();
    const r = await fetch("https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=open_id", {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      body: JSON.stringify({
        receive_id: receiveId || creds.defaultOpenId,
        msg_type: "interactive",
        content: JSON.stringify(cardObj),
      }),
    });
    const j = await r.json();
    if (j.code !== 0) log(`发卡片失败: ${JSON.stringify(j).slice(0, 220)}`);
    else log(`卡片已发 message_id=${j?.data?.message_id}`);
    return j;
  } catch (e) { log(`发卡片异常: ${e}`); return null; }
}

/** 处理卡片按钮点击：把"点击"变成一条决策消息投进目标会话 */
const CARD_INPUTS = "/home/cx/.config/feishu-bridge/card-inputs.json";
function stashInput(mid, name, value) {
  try {
    let m = {};
    try { m = JSON.parse(fs.readFileSync(CARD_INPUTS, "utf8")); } catch { /* 首次 */ }
    m[mid] = { name, value, ts: Date.now() };
    const keys = Object.keys(m);
    if (keys.length > 200) for (const k of keys.slice(0, keys.length - 200)) delete m[k];
    fs.writeFileSync(CARD_INPUTS, JSON.stringify(m));
  } catch (e) { log(`缓存输入框失败: ${e}`); }
}
function takeInput(mid, name) {
  try {
    const m = JSON.parse(fs.readFileSync(CARD_INPUTS, "utf8"));
    const hit = m[mid];
    if (hit && (!name || hit.name === name) && Date.now() - hit.ts < 30 * 60 * 1000) return String(hit.value ?? "");
  } catch { /* ignore */ }
  return "";
}

async function handleCardAction(data) {
  const v = data?.action?.value ?? data?.event?.action?.value ?? {};
  // CCB 签字/驳回按钮：直接由桥接以"卡片回调"为凭证签署（AG 无法伪造 operator）
  // 表单提交：输入框里写意见 → 记录 + 退回重评（不再是"一点即终结"）
  const fv = data?.action?.form_value ?? data?.event?.action?.form_value
          ?? data?.action?.input_value ?? data?.event?.action?.input_value ?? {};
  // 飞书把输入框内容单独作为一次 action 事件发来（actionKeys: tag/input_value/name）⇒ 缓存待用
  const actKeys = Object.keys(data?.action ?? {});
  if (data?.action?.input_value !== undefined && actKeys.includes("name")) {
    const mid0 = data?.context?.open_message_id ?? data?.event?.context?.open_message_id ?? "card";
    stashInput(mid0, String(data?.action?.name ?? ""), data.action.input_value);
    log(`缓存输入框内容：${mid0.slice(0, 14)}… name=${data.action.name} len=${String(data.action.input_value).length}`);
    return { toast: { type: "info", content: "已记下你的输入，请点『提交意见并退回重评』" } };
  }
  // 诊断：把原始回调落盘（飞书 2.0 的传参形态可能不同，便于事后复算）
  try {
    fs.appendFileSync("/home/cx/dptest/reports/feishu-card-actions.jsonl",
      JSON.stringify({ ts: new Date().toISOString(), value: v, form_value: fv,
                       keys: Object.keys(data ?? {}), actionKeys: Object.keys(data?.action ?? {}) }) + "\n");
  } catch { /* ignore */ }
  if (v.op === "ccb_opinion" || (fv && fv.opinion !== undefined && v.op !== "ccb_sign")) {
    const op = data?.operator?.open_id ?? data?.event?.operator?.open_id ?? "";
    const mid = data?.context?.open_message_id ?? data?.event?.context?.open_message_id ?? "card";
    const pick = (...cands) => cands.map((x) => (x == null ? "" : String(x))).find((s) => s.trim()) ?? "";
    let opinion = (pick(typeof fv === "string" ? fv : fv.opinion, (fv || {}).text, v.opinion,
                        data?.action?.input_value, data?.event?.action?.input_value) || "").trim();
    if (!opinion) opinion = takeInput(mid, "opinion").trim();       // ← 取缓存（飞书把输入框内容单独发过）
    // 若用户把命令前缀也贴进来了（#ccb 意见 <id> …），剥掉前缀只留正文
    opinion = opinion.replace(/^#ccb\s*意见\s*\S+\s*/, "").trim();
    opinion = opinion || "（总裁未附文字，但要求重评）";
    try {
      const out = execFileSync("python3", ["/home/cx/dptest/tools/feishu-bridge/ccb.py", "--handle",
        `#ccb 意见 ${v.item} ${opinion}`, "--from", "总裁", "--source", "feishu-owner",
        "--msg-id", mid, "--open-id", op, "--operator", op, "--via", "card-callback"], { encoding: "utf8", timeout: 40000 });
      let toast = "已退回重评";
      for (const line of out.trim().split("\n").filter(Boolean)) {
        const m = JSON.parse(line);
        if (m.type === "card") await feishuSendCard(m.payload, creds.defaultOpenId);
        else { await feishuSend(m.payload, creds.defaultOpenId); toast = String(m.payload).slice(0, 40); }
      }
      log(`CCB 卡片意见：${v.item} by ${op.slice(0, 12)} | ${opinion.slice(0, 40)}`);
      return { toast: { type: "success", content: toast } };
    } catch (e) {
      log(`CCB 卡片意见失败: ${e}`);
      return { toast: { type: "error", content: "提交失败（详见日志）" } };
    }
  }
  if (v.op === "ccb_opinion_request") {
    const op = data?.operator?.open_id ?? data?.event?.operator?.open_id ?? "";
    if (!ALLOW.has(op)) return { toast: { type: "error", content: "无权操作" } };
    try {
      fs.writeFileSync("/home/cx/.config/feishu-bridge/pending-opinion.json",
        JSON.stringify({ item: v.item, ts: Date.now() }));
    } catch (e) { log(`写待意见状态失败: ${e}`); }
    log(`进入待意见状态：${v.item} by ${op.slice(0, 12)}`);
    return { toast: { type: "success", content: `请直接发一条文字，我把它记为你对 ${v.item} 的意见并退回重评` } };
  }
  if (v.op === "ccb_sign") {
    const op = data?.operator?.open_id ?? data?.event?.operator?.open_id ?? "";
    const mid = data?.context?.open_message_id ?? data?.event?.context?.open_message_id ?? "card";
    try {
      const out = execFileSync("python3", ["/home/cx/dptest/tools/feishu-bridge/ccb.py", "--handle",
        `#ccb 签字 ${v.item} ${v.verdict} ${v.note || ""}`, "--from", "总裁", "--source", "feishu-owner",
        "--msg-id", mid, "--open-id", op, "--operator", op, "--via", "card-callback"], { encoding: "utf8", timeout: 40000 });
      let toast = "已处理";
      for (const line of out.trim().split("\n").filter(Boolean)) {
        const m = JSON.parse(line);
        if (m.type === "card") await feishuSendCard(m.payload, creds.defaultOpenId);
        else { await feishuSend(m.payload, creds.defaultOpenId); toast = String(m.payload).slice(0, 40); }
      }
      log(`CCB 卡片签字：${v.item} ${v.verdict} by ${op.slice(0, 12)}`);
      return { toast: { type: "success", content: toast } };
    } catch (e) {
      log(`CCB 卡片签字失败: ${e}`);
      return { toast: { type: "error", content: "签字失败（详见日志）" } };
    }
  }
  const op = data?.operator?.open_id ?? data?.operator?.openId ?? data?.event?.operator?.open_id ?? "unknown";
  log(`卡片点击 by ${op}: ${JSON.stringify(v).slice(0, 200)}`);
  const alias = String(v.to ?? DEFAULT_ALIAS);
  const hit = findByAlias(alias);
  const targets = hit ? [hit] : route(alias).targets;
  if (!targets.length) return { toast: { type: "error", content: `找不到目标：${alias}` } };
  const text = String(v.text ?? `（卡片点击：${alias}）`);
  const ids = targets.map((t) => {
    if (String(extra?.via ?? "").startsWith("IM") || !extra?.via) writeImContext(t.sid, chatId, messageId);
    const rec = deliver(t.sid, text, op, { via: "卡片按钮", cardValue: v });
    return `${t.name}(${rec.id.slice(0, 8)})`;
  });
  log(`卡片决策 → ${ids.join(", ")} | ${text.slice(0, 60)}`);
  return { toast: { type: "success", content: `已投递：${targets.map((t) => t.name).join("、")}` } };
}


// ── 回声防护·内容指纹：把我们自己发出去过的内容哈希记下来，入站命中即跳过 ──
const PUB_LOG = "/home/cx/dptest/reports/im-published.jsonl";
let _pubHashes = null, _pubAt = 0;
function outboundHashes() {
  const now = Date.now();
  if (_pubHashes && now - _pubAt < 60000) return _pubHashes;
  const set = new Set();
  try {
    for (const line of fs.readFileSync(PUB_LOG, "utf8").split("\n")) {
      if (!line.trim()) continue;
      try { const r = JSON.parse(line); if (r.text_hash) set.add(r.text_hash); } catch { /* ignore */ }
    }
  } catch { /* ignore */ }
  _pubHashes = set; _pubAt = now; return set;
}
function isEcho(text) {
  try {
    const h = createHash("sha256").update(String(text)).digest("hex").slice(0, 16);
    return outboundHashes().has(h);
  } catch { return false; }
}

// ── 幂等 ────────────────────────────────────────────────────────────
let seen = new Set();
try { seen = new Set(JSON.parse(fs.readFileSync(SEEN_FILE, "utf8"))); } catch { /* 首次 */ }
function remember(id) {
  seen.add(id);
  if (seen.size > 2000) seen = new Set([...seen].slice(-1000));
  try { fs.writeFileSync(SEEN_FILE, JSON.stringify([...seen])); } catch { /* ignore */ }
}

/** 取默认目标：按 DEFAULT_ALIASES 顺序找第一个存在的会话；找不到才用内置兜底 */
function pickDefault() {
  for (const a of DEFAULT_ALIASES) {
    const hit = findByAlias(a);
    if (hit) return hit;
  }
  return { name: DEFAULT_ALIASES[0], sid: FALLBACK_SID };
}

// ── 文本决策捕获：把"一个字"的回复解释成明确决策（带 TTL，避免长期误读）──
function expandDecision(raw) {
  const p = "/home/cx/.config/feishu-bridge/pending-decision.json";
  try {
    const d = JSON.parse(readFileSync(p, "utf8"));
    const ageMin = (Date.now() - new Date(d.created.replace(" ", "T")).getTime()) / 60000;
    if (ageMin > (d.ttl_min || 120)) return null;
    const key = raw.trim().toUpperCase();
    for (const dec of d.decisions || []) {
      for (const [k, v] of Object.entries(dec.options || {})) {
        if (k.toUpperCase() === key) {
          return { id: dec.id, key: k, meaning: v, text: `【决策】${dec.ask} → ${k}：${v}（总裁在飞书回复「${raw.trim()}」，由桥接解释）` };
        }
      }
    }
  } catch (e) { /* 无待决清单 */ }
  return null;
}

async function handleText(text, openId, messageId = "", chatId = "") {
  let t = String(text).trim();
  // 待意见状态：总裁点了"我要写意见"后的下一条文字 = 意见（用真实 message_id 核验身份）
  if (!t.startsWith("#") && ALLOW.has(openId)) {
    try {
      const pend = JSON.parse(fs.readFileSync("/home/cx/.config/feishu-bridge/pending-opinion.json", "utf8"));
      if (pend?.item && Date.now() - pend.ts < 30 * 60 * 1000) {
        fs.unlinkSync("/home/cx/.config/feishu-bridge/pending-opinion.json");
        const out = execFileSync("python3", ["/home/cx/dptest/tools/feishu-bridge/ccb.py", "--handle",
          `#ccb 意见 ${pend.item} ${t}`, "--from", "总裁", "--source", "feishu-owner",
          "--msg-id", messageId, "--open-id", openId], { encoding: "utf8", timeout: 40000 });
        for (const line of out.trim().split("\n").filter(Boolean)) {
          const m = JSON.parse(line);
          if (m.type === "card") await feishuSendCard(m.payload, creds.defaultOpenId);
          else await feishuSend(m.payload, creds.defaultOpenId);
        }
        log(`待意见转为意见：${pend.item} ← ${t.slice(0, 40)}`);
        return;
      }
    } catch { /* 无待意见状态 */ }
  }
  const dec = expandDecision(t);
  if (dec) { t = dec.text; }
  // ── CCB / 评审会命令（#ccb … / #review …）──
  if (/^#(ccb|review)\b/i.test(t)) {
    const who = (ALLOW.has(openId) ? "总裁" : openId);
    try {
      const out = execFileSync("python3", ["/home/cx/dptest/tools/feishu-bridge/ccb.py", "--handle", t, "--from", who,
                 "--source", (ALLOW.has(openId) ? "feishu-owner" : "agent-cli"),
                 "--msg-id", messageId, "--open-id", openId],
                               { encoding: "utf8", timeout: 40000 });
      for (const line of out.trim().split("\n").filter(Boolean)) {
        const msg = JSON.parse(line);
        if (msg.type === "card") await feishuSendCard(msg.payload, openId);
        else await feishuSend(msg.payload, openId);
      }
      log(`CCB 命令已处理: ${t.slice(0, 60)}`);
    } catch (e) {
      log(`CCB 处理失败: ${e}`);
      await feishuSend("CCB 命令处理失败（详见 feishu-bridge.log）", openId);
    }
    return;
  }
  if (/^#(list|agents)\b/i.test(t)) {
    loadAgents(true);
    const rows = [...agents.values()].sort((a, b) => a.name.localeCompare(b.name));
    await feishuSend(`可用 AGENT（${rows.length}）:\n` + rows.map((a) => `· ${a.name}`).join("\n") + "\n\n用法：@名字 内容（可点名多个）", openId);
    return;
  }
  if (/^#help\b/i.test(t)) {
    await feishuSend("用法：\n· @陈小九-DP 你好 → 投给该会话\n· @陈小九-QWFN1004 @陈小九-DP 对齐一下 → 群发（群聊语义）\n· 陈小九-QWFN1004: 内容 → 行首点名\n· 不点名 → 默认会话 陈小九-DP\n· #list 看可用名字", openId);
    return;
  }
  let r = route(t);
  // ── 硬拦：Strata 正在服务时，拒绝向 27B 绑定会话投递（2026-10-07 卡死事故，总裁批准硬拦）──
  const HARD_BLOCK_27B = true;
  if (HARD_BLOCK_27B && /27B/i.test((r.targets || []).map((x) => x.name).join(","))) {
    let serving = false;
    try {
      const mres = await fetch("http://127.0.0.1:8080/metrics", { signal: AbortSignal.timeout(4000) });
      serving = Boolean((((await mres.json()) || {}).engine || {}).kv);
    } catch { serving = false; }
    if (serving) {
      const names = (r.targets || []).map((x) => x.name).join("、");
      log(`硬拦：Strata 服务中，拒绝向 27B 会话投递（${names}）`);
      if (ACK) await feishuSend(`⛔ 已拦截：Strata 正在服务，24GB 显存不能同时跑 27B（目标 ${names}）。\n` +
        `请先用 /metrics 确认 Strata 空闲，或改投 陈小九-QW-FN（不绑 27B）。`, openId);
      return;
    }
  }
  // 例外：决策类消息（【决策·…】）固定投编排者（陈小九-DP），不随默认目标漂移
  const DECISION_ROUTE = /^【决策[·:：]/.test(t) || /#(ccb|review)\b/i.test(t) || /\bCCB-\d{8}-\d+\b/.test(t) || /\bREV-\d{8}-\d+\b/.test(t);
  if (DECISION_ROUTE && r.why === "默认会话") {
    const dp = findByAlias("陈小九-DP");
    if (dp) {
      const rec = deliver(dp.sid, t, openId, { via: "决策(例外路由)" });
      log(`决策/CCB 类消息例外路由 → 陈小九-DP(${rec.id.slice(0, 8)})`);
      if (ACK) await feishuSend("→ 已投递：陈小九-DP（决策/CCB 类消息固定投编排者）", openId);
      return;
    }
  }
  // 需求2：没点名（默认路由）时，走"QW 优先 + 回执驱动 fallback 到 DP"
  if (r.why === "默认会话") {
    const fb = await sendWithFallback(r.body, openId, { via: "IM默认", chatId, messageId });
    if (fb.rec) {
      log(`默认投递(带回执)：${fb.tried.join(" → ")}`);
      if (ACK) await feishuSend(`→ 已投递：${fb.targets[0].name}` + (fb.tried.length > 1 ? `（主目标不通，已回落）` : ""), openId);
      return;
    }
    log(`默认投递全部失败：${fb.tried.join(" → ")}`);
  }
  if (!r.body) { log("点名但正文为空，忽略"); return; }
  const delivered = r.targets.map((a) => {
    writeImContext(a.sid, chatId, messageId);
    const rec = deliver(a.sid, r.body, openId, { via: `IM: ${r.why}` });
    return `${a.name}(${rec.id.slice(0, 8)})`;
  });
  log(`路由[${r.why}] → ${delivered.join(", ")} | ${r.body.slice(0, 60)}`);
  // 保护：看起来像在点名、但没被识别的 → 明确提示，避免静默发错人
  let hint = "";
  if (r.why === "默认会话") {
    const looksAddressed = /^\s*@?[^\s:：,，]{2,24}\s*[:：,，]/.test(t) || /@\s*[^\s]{2,24}/.test(t);
    if (looksAddressed) {
      loadAgents(true);
      const names = [...new Set([...agents.values()].map((a) => a.name))].sort();
      hint = `\n⚠️ 没识别出收件人，已按默认发给「${r.targets[0].name}」。\n可用名字（#list 看全部）：${names.slice(0, 8).join("、")}…`;
    }
  }
  const decHint = dec ? `（已理解为：${dec.id} → ${dec.key}）` : "";
  if (ACK) await feishuSend(`→ 已投递：${r.targets.map((a) => a.name).join("、")}${decHint}${hint}`, openId);
}

// ── CLI: --route-test "<文本>" 只读打印路由判定（不投递、不发飞书）──
if (process.argv.includes("--route-test")) {
  const i = process.argv.indexOf("--route-test");
  const txt = process.argv[i + 1] ?? "";
  loadAgents(true);
  normIndex = buildNormIndex();
  const r = route(txt);
  console.log(JSON.stringify({ input: txt, why: r.why,
    targets: (r.targets || []).map((t) => t.name), body: r.body }, null, 1));
  process.exit(0);
}

// ── CLI: --escalation-tick 手动跑一次升级检查（也便于外部 cron 兜底）──
if (process.argv.includes("--escalation-tick")) {
  await escalationTick();
  console.log("  escalation tick done");
  process.exit(0);
}

// ── CLI: --route-debug 打印默认路由解析顺序（只读，不投递）──
if (process.argv.includes("--route-debug")) {
  loadAgents(true);
  console.log(JSON.stringify({
    order: DEFAULT_ALIASES.map((a) => {
      const hit = findByAlias(a);
      return { alias: a, resolved: hit ? hit.name : null, sid: hit ? hit.sid.slice(0, 20) : null,
               exists: hit ? sessionExists(hit.sid) : false };
    }),
  }, null, 2));
  process.exit(0);
}

// ── CLI 调试模式（--fake-dm 干跑：只解释决策，不投递/不发飞书）──
if (process.argv.includes("--fake-dm")) {
  const i = process.argv.indexOf("--fake-dm");
  const txt = process.argv[i + 1] || "";
  const dec = expandDecision(txt);
  console.log(JSON.stringify({ input: txt, expanded: dec ? { id: dec.id, key: dec.key, text: dec.text } : null }, null, 2));
  process.exit(0);
}

// ── CLI 调试模式 ─────────────────────────────────────────────────────
const argv = process.argv.slice(2);
if (argv[0] === "--route") {
  loadAgents(true);
  const r = route(argv.slice(1).join(" "));
  console.log(JSON.stringify({ why: r.why, body: r.body, targets: r.targets.map((a) => ({ name: a.name, sid: a.sid })) }, null, 2));
  process.exit(0);
}
if (argv[0] === "--agents") {
  loadAgents(true);
  console.log([...agents.values()].map((a) => `${a.name}\t${a.sid}`).join("\n"));
  process.exit(0);
}
// --ask "<标题>" "<正文>" "按钮标签=>回传文本" ["按钮标签=>回传文本"...] [--to 别名]
if (argv[0] === "--ask") {
  const rest = argv.slice(1);
  const toIdx = rest.indexOf("--to");
  const toAlias = toIdx >= 0 ? rest[toIdx + 1] : DEFAULT_ALIAS;
  const pos = (toIdx >= 0 ? rest.slice(0, toIdx) : rest);
  const [title, body, ...btns] = pos;
  loadAgents(true);
  const actions = (btns.length ? btns : ["好的=>收到", "取消=>已取消"]).map((b) => {
    const [label, reply] = b.split("=>");
    return {
      tag: "button",
      text: { tag: "plain_text", content: (label ?? "按钮").trim() },
      type: /取消|不/.test(label ?? "") ? "default" : "primary",
      value: { to: toAlias, text: (reply ?? label ?? "").trim() },
    };
  });
  const card = {
    config: { wide_screen_mode: true },
    header: { template: "blue", title: { tag: "plain_text", content: String(title ?? "来自 DSH") } },
    elements: [
      { tag: "div", text: { tag: "lark_md", content: String(body ?? "") } },
      { tag: "action", actions },
      { tag: "note", elements: [{ tag: "plain_text", content: `点按钮 = 回传决策到 ${toAlias}` }] },
    ],
  };
  const j = await feishuSendCard(card, creds.defaultOpenId);
  console.log(JSON.stringify({ ok: j?.code === 0, message_id: j?.data?.message_id ?? null }));
  process.exit(j?.code === 0 ? 0 : 1);
}
if (argv[0] === "--card") {
  const card = JSON.parse(fs.readFileSync(argv[1], "utf8"));
  const j = await feishuSendCard(card, argv[2]);
  console.log(JSON.stringify({ ok: j?.code === 0, message_id: j?.data?.message_id ?? null }));
  process.exit(j?.code === 0 ? 0 : 1);
}

// ── 长连接 ──────────────────────────────────────────────────────────
const dispatcher = new lark.EventDispatcher({}).register({
  // 卡片按钮点击（与消息事件同一条长连接，无需 webhook）
  "card.action.trigger": async (data) => {
    try { return await handleCardAction(data); }
    catch (e) { log(`卡片处理异常: ${e?.stack ?? e}`); return { toast: { type: "error", content: "处理失败" } }; }
  },
  "im.message.receive_v1": async (data) => {
    try {
      const msg = data?.message ?? {};
      const openId = data?.sender?.sender_id?.open_id ?? "unknown";
      const messageId = msg.message_id ?? randomUUID();
      if (sentIds.has(messageId)) { log(`回声忽略（自己发出的消息） ${messageId}`); return; }
      if (seen.has(messageId)) { log(`dup ignored ${messageId}`); return; }
      // 审计：记录入站消息 id / chat（签字核验与追溯用）
      try {
        fs.appendFileSync("/home/cx/dptest/reports/feishu-inbound.jsonl",
          JSON.stringify({ ts: new Date().toISOString(), message_id: messageId, chat_id: msg.chat_id,
                           chat_type: msg.chat_type, open_id: openId, text: String((msg.content ? JSON.parse(msg.content).text : "") || "").slice(0, 200) }) + "\n");
      } catch { /* ignore */ }
      let text = "";
      try { text = JSON.parse(msg.content ?? "{}").text ?? ""; } catch { text = String(msg.content ?? ""); }
      text = String(text).replace(/@_user_\d+/g, " ").trim();
      log(`DM from ${openId} chat=${msg.chat_type ?? "?"}: ${text.slice(0, 100)}`);
      if (ALLOW.size && !ALLOW.has(openId)) {
        // 换应用后 open_id 会变：仅在"认主窗口"（creds.allowLearn，由 use-app.sh 打开）内自动认主
        if (creds.allowLearn === true || process.env.FEISHU_ALLOW_LEARN === "1") {
          log(`sender ${openId} 不在白名单（旧应用 open_id）→ 自动认主`);
          learnOwner(openId);
        } else {
          log(`sender ${openId} 不在白名单，忽略`); remember(messageId); return;
        }
      }
      if (!text) { remember(messageId); return; }
      // ECHO_GUARD：机器人发的消息 / 自测 / 回执类内容不回投（防回声循环）
      const sType = data?.sender?.sender_type ?? "";
      if (sType === "app") { log(`跳过回声：发送者是机器人（${openId.slice(0, 10)}）`); remember(messageId); return; }
      if (isEcho(text)) { log(`跳过回声：内容指纹命中（我们自己发出的内容）`); remember(messageId); return; }
      if (/^\s*\[自测\]/.test(String(text)) || String(text).includes("回复方式（重要）") || /^→ 已投递/.test(String(text).trim())) {
        log("跳过回声：自测/回执类内容"); remember(messageId); return;
      }
      await handleText(text, openId, messageId, msg.chat_id ?? "");
      remember(messageId);
    } catch (e) { log(`处理异常: ${e?.stack ?? e}`); }
  },
});

setInterval(() => { escalationTick().catch(() => {}); }, 5 * 60 * 1000);

const wsClient = new lark.WSClient({ appId: creds.appId, appSecret: creds.appSecret, loggerLevel: lark.LoggerLevel.info });
loadAgents(true);
log(`feishu-bridge v2 启动: 默认=${DEFAULT_ALIAS} 已解析 AGENT ${agents.size} 个: ${[...agents.values()].map((a) => a.name).join(", ")}`);
wsClient.start({ eventDispatcher: dispatcher });

process.on("SIGTERM", () => { log("收到 SIGTERM，退出"); process.exit(0); });
process.on("unhandledRejection", (e) => log(`unhandledRejection: ${e}`));
