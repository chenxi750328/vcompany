/**
 * bridge-multi.mjs —— 多机器人桥接：一个飞书应用 = 一条长连接 = 一个会话身份
 *
 * 与单机器人版（bridge.mjs）的区别：
 *   · 路由靠【机器人身份】而不是名字解析 ⇒ 不会猜错人（今天 QW27B1001 被误唤醒就是这个原因）
 *   · 每个机器人用自己的凭据发言/回执 ⇒ 群里成员列表 = 真实参与方（能看 ALL、能增删、能原生 @）
 *   · 仍保留"显式点名"覆盖：群消息里写了别的 AG 名字 → 投给那个会话
 *
 * 配置：~/.config/feishu-bridge/apps.json（apps[] 里填 appId/appSecret 即生效；空凭据的跳过）
 * 用法：node bridge-multi.mjs            # 常驻（systemd 用）
 *       node bridge-multi.mjs --check    # 只校验配置与绑定，不连飞书
 */
import * as lark from "@larksuiteoapi/node-sdk";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { randomUUID, createHash } from "node:crypto";

const APPS = path.join(os.homedir(), ".config", "feishu-bridge", "apps.json");
const CREDS = path.join(os.homedir(), ".config", "feishu-bridge", "creds.json");
// 只接受"真人"（默认=总裁本人）的消息；机器人（其它 app）一律视为回声，不投递。
// 单机器人桥本来就有 ALLOW 白名单，多机器人桥此前漏了 —— 这就是回声漏进来的根因。
const OWNERS = path.join(os.homedir(), ".config", "feishu-bridge", "learned-owners.json");
function learnedOwners() { try { return JSON.parse(fs.readFileSync(OWNERS, "utf8")); } catch { return {}; } }
function rememberOwner(appId, openId) {
  try {
    const m = learnedOwners(); m[appId] = openId;
    fs.writeFileSync(OWNERS, JSON.stringify(m, null, 2));
    log(`已学习 ${appId.slice(0, 14)}… 的本人 open_id=${String(openId).slice(0, 14)}…（open_id 按应用作用域不同）`);
  } catch { /* ignore */ }
}

function allowedHumans() {
  try {
    const c = JSON.parse(fs.readFileSync(CREDS, "utf8"));
    const extra = (process.env.MM_ALLOWED_HUMANS || "").split(",").map((x) => x.trim()).filter(Boolean);
    return new Set([c.defaultOpenId, ...extra].filter(Boolean));
  } catch { return new Set(); }
}
const MAILBOX = path.join(process.env.DSH_HOME || path.join(os.homedir(), ".dsh-02"), "storages", "session-mail");
const PROJ = path.join(process.env.DSH_HOME || path.join(os.homedir(), ".dsh-02"), "storages", "session_projcache", "sessions");
const CTX_DIR = "/home/cx/dptest/reports/im-context";
const LOG = "/home/cx/dptest/reports/feishu-bridge-multi.log";
const SENT_LEDGER = "/home/cx/dptest/reports/sent-messages.jsonl";

// 回声防护：自己（或同群其它机器人）发出的消息会被群事件回灌，
// 若不过滤 ⇒ AG 回复自己的消息，形成自答循环。
let sentIds = new Set();
function reloadSent() {
  try {
    const rows = fs.readFileSync(SENT_LEDGER, "utf8").split("\n").filter(Boolean);
    sentIds = new Set(rows.map((l) => { try { return JSON.parse(l).message_id; } catch { return null; } }).filter(Boolean));
  } catch { /* 台账不存在 ⇒ 空集，不阻断 */ }
}
reloadSent();
setInterval(reloadSent, 30000);

function log(m) {
  const line = `[${new Date().toISOString()}] ${m}`;
  console.log(line);
  try { fs.appendFileSync(LOG, line + "\n"); } catch { /* ignore */ }
}

function titleOf(sid) {
  try {
    const j = JSON.parse(fs.readFileSync(path.join(PROJ, `${sid}.json`), "utf-8"));
    const t = ((j.record || {}).rows || {}).title;
    return (t && typeof t.val === "string") ? t.val : null;
  } catch { return null; }
}
function sessionByTitle(name) {
  const norm = (s) => String(s ?? "").toLowerCase().replace(/[\s\-_]/g, "");
  const want = norm(name);
  const all = [];
  for (const f of fs.readdirSync(PROJ)) {
    if (!f.endsWith(".json")) continue;
    const sid = f.replace(/\.json$/, "");
    const t = titleOf(sid);
    if (t) all.push({ sid, title: t });
  }
  // ① 原始字面完全一致优先（避免 陈小九-QWFN 被 陈小九-QW-FN 的归一化撞名抢走）
  const exact = all.find((x) => x.title === name);
  if (exact) return exact;
  // ② 归一化完全一致
  const normed = all.filter((x) => norm(x.title) === want);
  if (normed.length === 1) return normed[0];
  // ③ 多个候选：优先更短（更接近原名）
  if (normed.length > 1) return normed.sort((a, b) => a.title.length - b.title.length)[0];
  return null;
}
// 最具体优先：长标题先匹配，避免 "陈小九-QWFN" 抢走 "陈小九-QWFN1010"/"陈小九-QWFN21010"
function specificFirst(list) { return [...list].sort((a, b) => b.title.length - a.title.length); }
function allSessions() {
  const out = [];
  for (const f of fs.readdirSync(PROJ)) {
    if (!f.endsWith(".json")) continue;
    const sid = f.replace(/\.json$/, "");
    const t = titleOf(sid);
    if (t) out.push({ sid, title: t });
  }
  return out;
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

const DEDUP = path.join(os.homedir(), ".config", "feishu-bridge", "delivered-msgids.json");
function seenMessage(toSid, messageId) {
  if (!messageId) return false;
  try {
    const m = JSON.parse(fs.readFileSync(DEDUP, "utf8"));
    const key = `${toSid}|${messageId}`;
    if (m[key]) return true;
    m[key] = Date.now();
    const keys = Object.keys(m);
    if (keys.length > 500) for (const k of keys.slice(0, keys.length - 500)) delete m[k];
    fs.writeFileSync(DEDUP, JSON.stringify(m));
  } catch { /* ignore */ }
  return false;
}

function safeSlice(text, cap) {
  // 2026-10-14 D5：直接 slice 会把 emoji 代理对切成孤立代理 ⇒ 下游 encode('utf-8') 抛
  // UnicodeEncodeError。这里保证不切断代理对。
  const s = String(text);
  if (s.length <= cap) return { text: s, truncated: false };
  let cut = cap;
  const code = s.charCodeAt(cut - 1);
  if (code >= 0xd800 && code <= 0xdbff) cut -= 1;   // 落在高代理上 ⇒ 回退一个码元
  return { text: s.slice(0, cut), truncated: true };
}

function deliver(toSid, text, from, extra = {}) {
  // 2026-10-14 对抗测试 D1/D4：原来教内联 "<你的回答>"，正文含双引号/反引号/$( ) 时会丢消息甚至执行命令
  const HINT = "\n\n—— 回复方式（重要）：用 heredoc 发，正文含引号/换行/以 - 开头都不会丢：\n"
    + "  python3 /home/cx/dptest/tools/feishu-bridge/reply-im.py --text-file - <<'IMEOF'\n<你的回答>\nIMEOF\n"
    + "  python3 /home/cx/dptest/tools/feishu-bridge/group-send.py --text-file - <<'IMEOF'\n<你的回答>\nIMEOF\n"
    + "  （回原渠道用前者，广播用后者；两者都零转义）";
  // D5：入站正文超长原来无提示、无日志地砍掉（8001 丢尾字、20480 只留 8000）
  const sliced = safeSlice(text, 8000);
  const body = sliced.truncated
    ? `${sliced.text}\n\n⚠️【入站截断】原文 ${String(text).length} 字符，只投递前 ${sliced.text.length} 字符（reply-im/group-send 无长度上限，回答不受此限）`
    : sliced.text;
  if (sliced.truncated) log(`入站正文截断：${sliced.text.length}/${String(text).length} 字符 ⇒ ${toSid}`);
  const rec = { id: randomUUID(), from: `feishu:${from}`, to: toSid,
                text: body + (extra.imOrigin ? HINT : ""),
                ts: new Date().toISOString(), tag: "im", ...extra };
  fs.mkdirSync(MAILBOX, { recursive: true });
  fs.appendFileSync(path.join(MAILBOX, `${toSid}.jsonl`), JSON.stringify(rec) + "\n");
  if (extra.imOrigin && extra.chatId) {
    try {
      fs.mkdirSync(CTX_DIR, { recursive: true });
      fs.writeFileSync(`${CTX_DIR}/${toSid}.json`,
        JSON.stringify({ chat_id: extra.chatId, message_id: extra.messageId ?? "", ts: Date.now() / 1000 }));
    } catch { /* ignore */ }
  }
  return rec;
}

function loadCfg() {
  try { return JSON.parse(fs.readFileSync(APPS, "utf-8")); }
  catch (e) { log(`配置读取失败：${e}`); return { apps: [] }; }
}

async function sendAs(app, receiveIdType, receiveId, text) {
  const client = new lark.Client({ appId: app.appId, appSecret: app.appSecret });
  await client.im.message.create({
    params: { receive_id_type: receiveIdType },
    data: { receive_id: receiveId, msg_type: "text", content: JSON.stringify({ text }) },
  });
}

async function main() {
  const cfg = loadCfg();
  const sessions = specificFirst(allSessions());
  const plan = cfg.apps.map((a) => {
    const bound = sessionByTitle(a.session);
    return { ...a, boundSid: bound?.sid ?? null, boundTitle: bound?.title ?? null,
             ready: Boolean(a.appId && a.appSecret && bound?.sid) };
  });

  if (process.argv.includes("--check")) {
    console.log(JSON.stringify({
      mode: cfg.mode, fallbackBot: cfg.fallbackBot, sharedChatId: cfg.sharedChatId,
      apps: plan.map((p) => ({ bot: p.bot, session: p.session, bound: p.boundTitle ?? "❌未找到",
                               sid: p.boundSid?.slice(0, 20) ?? null, hasSecret: Boolean(p.appId && p.appSecret),
                               ready: p.ready })),
      knownSessions: sessions.map((s) => s.title).slice(0, 40),
    }, null, 2));
    process.exit(0);
  }

  // 只读路由复算：node bridge-multi.mjs --route-test "@陈小九-QWFN1010 你好"
  if (process.argv.includes("--route-test")) {
    const text = process.argv.slice(process.argv.indexOf("--route-test") + 1).join(" ");
    const titleMatches = (txt) => sessions.filter((s) => {
      const parts = s.title.split("-").map((x) => x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
      return new RegExp(parts.join("\\s*[-_·]\\s*"), "i").test(txt);
    });
    const out = plan.filter((p) => p.ready).map((p) => {
      const matches = titleMatches(text);
      const best = matches.length ? matches[0] : { sid: p.boundSid, title: p.boundTitle };
      return { bot: p.bot, bound: p.boundTitle,
              target: best.title, sid: best.sid.slice(0, 20),
              why: best.sid === p.boundSid ? "机器人身份" : "文中点名",
              matchedTitles: matches.map((m) => m.title) };
    });
    console.log(JSON.stringify({ text, out }, null, 2));
    process.exit(0);   // 否则顶层 setInterval 让进程挂住，诊断模式无法在管道里使用
  }

  // 合成投递复算（不经过飞书 WS，走同一个 deliver() 路径）：
  //   node bridge-multi.mjs --inject "文本" [--bot 陈小九d]
  // 用途：验证「机器人身份/文中点名 → 会话 → 回复闭环」是否通，不伪造飞书事件。
  if (process.argv.includes("--inject")) {
    const idx = process.argv.indexOf("--inject");
    const rest = process.argv.slice(idx + 1);
    const botArg = rest.includes("--bot") ? rest[rest.indexOf("--bot") + 1] : null;
    const text = rest.filter((a) => a !== "--bot" && a !== botArg).join(" ");
    const p = plan.find((x) => x.ready && (!botArg || x.bot === botArg));
    if (!p) { console.log(JSON.stringify({ error: "无匹配机器人或绑定未就绪" })); process.exit(1); }
    const titleMatches = (txt) => sessions.filter((s) => {
      const parts = s.title.split("-").map((x) => x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
      return new RegExp(parts.join("\\s*[-_·]\\s*"), "i").test(txt);
    });
    const matches = titleMatches(text);
    const best = matches.length ? matches[0] : { sid: p.boundSid, title: p.boundTitle };
    const rec = deliver(best.sid, text, "synthetic-test", {
      imOrigin: true, chatId: cfg.sharedChatId, messageId: "synthetic-" + randomUUID().slice(0, 8),
    });
    console.log(JSON.stringify({
      bot: p.bot, bound: p.boundTitle, target: best.title, sid: best.sid,
      why: best.sid === p.boundSid ? "机器人身份" : "文中点名",
      mailbox: path.join(MAILBOX, `${best.sid}.jsonl`),
      ctx: `${CTX_DIR}/${best.sid}.json`,
      note: "合成投递：路由与回复闭环真实，但未经飞书 WS 事件",
      rec: { id: rec.id, ts: rec.ts },
    }, null, 2));
    process.exit(0);
  }
  const usable = plan.filter((p) => p.ready);
  if (!usable.length) {
    log("没有可用机器人（apps.json 里 appId/appSecret 为空或绑定会话未找到）—— 退出");
    process.exit(0);
  }
  log(`启动 ${usable.length} 个机器人：` + usable.map((p) => `${p.bot}→${p.boundTitle}`).join("、"));

  for (const app of usable) {
    const dispatcher = new lark.EventDispatcher({}).register({
      "im.message.receive_v1": async (data) => {
        try {
          const msg = data?.message ?? {};
          const openId = data?.sender?.sender_id?.open_id ?? "unknown";
          // ── ECHO_GUARD：防止"机器人→会话→机器人"回声循环 ──
          const senderType = data?.sender?.sender_type ?? "";
          // selfIds 判据已删除（app_id 与 open_id 无字符对应关系 —— QWFN 复算成立）
          try {
            fs.appendFileSync("/home/cx/dptest/reports/im-inbound-diag.jsonl", JSON.stringify({
              ts: new Date().toISOString(), bot: app.bot, sender: data?.sender ?? null,
              chat_type: msg.chat_type, chat_id: msg.chat_id, message_id: msg.message_id,
              text: String(JSON.parse(msg.content ?? "{}").text ?? "").slice(0, 80), mentions: data?.message?.mentions ?? data?.mentions ?? null,
            }) + "\n");
          } catch { /* ignore */ }
          const mentionsPre = data?.message?.mentions ?? data?.mentions ?? [];
          const myNamePre = String(app.bot || "").replace(/陈小九/, "").toLowerCase();
          const mentionedMePre = Array.isArray(mentionsPre) && mentionsPre.some((m) => {
            const nm = String((m && (m.name || m.key)) || "").toLowerCase();
            return nm.includes(myNamePre) || (app.boundTitle && nm.includes(String(app.boundTitle)));
          });
          const humans = allowedHumans();
          const lo = learnedOwners();
          const isHuman = (String(senderType) === "user") || (!senderType && !String(openId).startsWith("cli_"));
          let known = humans.has(openId) || lo[app.appId] === openId
            || (msg.chat_type === "group" && mentionedMePre);   // 群内明确@本机器人 ⇒ 视为对本人说话 ✓
          const bcastNow = (() => { try { return /@[_\s]*(全体|所有人|all|everyone)/i.test(String(JSON.parse(msg.content ?? "{}").text ?? "")); } catch { return false; } })();
          if (!known && isHuman && (msg.chat_type === "p2p" || (msg.chat_type === "group" && (mentionedMePre || bcastNow)))) {
            // 学习本人 open_id：私聊，或"群内真人明确 @ 了我"（机器人 @ 我时 sender_type=bot 会被排除）
            // 仅私聊学习过于严格 —— 实测会把总裁在群里的消息全拦（QW 会话"一直失败"的表象根因之一）
            log(`[${app.bot}] 私聊学习本人 open_id → ${String(openId).slice(0,14)}…`);
            rememberOwner(app.appId, openId);
            known = true;
          }
          if (!known) {
            {
              log(`[${app.bot}] 跳过回声/非白名单：sender=${String(openId).slice(0, 14)}…（真人=${isHuman}，已学=${Boolean(lo[app.appId])}）`);
              return;
            }
          }
          let text = "";
          try { text = JSON.parse(msg.content ?? "{}").text ?? ""; } catch { /* ignore */ }
          if (isEcho(text)) { log(`[${app.bot}] 跳过回声：内容指纹命中`); return; }
          if (sentIds.has(msg.message_id)) { log(`[${app.bot}] 回声忽略（自己发出的消息） ${msg.message_id}`); return; }
          if (!text.trim()) return;
          // 自测/回执/投递提示类内容不回投（避免自激）
          if (/^\s*\[自测\]/.test(text) || text.includes("回复方式（重要）") || /^→ 已投递/.test(text.trim())) {
            log(`[${app.bot}] 跳过：自测/回执类内容`); return;
          }
          // ── FULL_LISTEN_POLICY：拿到 im:message.group_msg 后，群内"非 @ 非点名"的普通消息
          //    只记日志、不投递（否则 QWFN 会变成全群垃圾桶）──
          const rawText = String(text);
          const isP2P = (msg.chat_type === "p2p");
          const hasMention = /@_user_\d+/.test(rawText) || /@[_\s]*(全体|所有人|all|everyone)/i.test(rawText);
          // 标题匹配：sessions 已按标题长度降序 ⇒ 最具体优先，避免 "陈小九-QWFN" 抢走 "陈小九-QWFN1010"
          const titleMatches = (txt) => sessions.filter((s) => {
            const parts = s.title.split("-").map((x) => x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
            return new RegExp(parts.join("\\s*[-_·]\\s*"), "i").test(txt);
          });
          const rawMatches = titleMatches(rawText);
          const namedOther = rawMatches.some((s) => s.sid !== app.boundSid);
          const nameMatchesSelf = rawMatches.some((s) => s.sid === app.boundSid);
          const mentions = data?.message?.mentions ?? data?.mentions ?? [];
          // 2026-10-14 修（致命 bug）：原来用**单字母子串**判断"@ 的是不是我" ——
          // 提及名 "chenxiaojiub" 里含 a/b/c 三个字母 ⇒ a/b/c 三个机器人都误判为"@ 的是我"，
          // 于是一条点名给 b 的消息同时投给了 b、c(DP)、a(QWFN1010)（实测日志逐条可查；d 因无 'd' 才正确跳过）。
          // 现改为：优先按被提及者 open_id 精确匹配；拿不到 open_id 时按**归一化后全等**的别名匹配。
          const _letter = String(app.bot || "").replace(/陈小九/, "").toLowerCase();
          const _norm = (s) => String(s || "").trim().toLowerCase().replace(/[\s_-]/g, "");
          const _aliases = new Set([_norm(app.bot), `chenxiaojiu${_letter}`, _letter]);
          const mentionedMe = Array.isArray(mentions) && mentions.some((m) => {
            const openId = m && m.id && (m.id.open_id || m.id.openId);
            if (app.ownOpenId && openId) return openId === app.ownOpenId;
            return _aliases.has(_norm(m && (m.name || m.key)));
          });
          const isBroadcastEarly = /@[_\s]*(全体|所有人|all|everyone)/i.test(text);   // TDZ 修复：就地计算，别引用后面才声明的 isBroadcast
          if (!isP2P && !isBroadcastEarly && Array.isArray(mentions) && mentions.length > 0 && !mentionedMe && !namedOther) {
            log(`[${app.bot}] 跳过：该消息 @ 的不是我（mentions=${mentions.map((m) => m.name || m.key).join(",")}）`);
            return;
          }
          // ── OWNER_GROUP_PLAIN（2026-10-13 建；2026-10-14 两次修）
          //    规则：群内"未 @ 机器人"的总裁消息 ⇒ **只由主编排席位接管**（其余仅记录，避免多份重复）。
          //    ① 2026-10-14a：总裁身份是两个 open_id（ou_536096f6… 本人确认值 + ou_23e1c29d… 历史值），
          //       原来只认后者 ⇒ 前者发的消息不被接管，表现为"有时 QWFN 回、有时 DP 回"。
          //    ② 2026-10-14b：**@ 了非机器人对象**（@某人/@_user_1）的消息原来会跳过本分支，
          //       于是四个机器人各自投自己绑定的会话 ⇒ 同一句话被 4 个席位收到、多个席位回（实测取证：
          //       "本条专门测试发给a的消息" 同时投给了 c(DP) 和 a(QWFN1010)）。现在总裁发的这类消息
          //       也按"未 @ 机器人"处理，只投主编排席位。
          const OWNER_OPEN_IDS = (process.env.MM_OWNER_OPEN_ID
            || "ou_536096f6e47821e73bb125ef1c360030,ou_23e1c29d2e66ad727f0bf892e6ddfee1")
            .split(",").map((x) => x.trim()).filter(Boolean);
          const OWNER_FALLBACK_TITLE = process.env.MM_OWNER_FALLBACK_TITLE || "陈小九-QWFN1010";
          const ownerPlain = OWNER_OPEN_IDS.includes(String(openId));
          const mentionsNonBot = hasMention && !mentionedMe;          // @ 的不是本机器人（可能是 @某人）
          const treatAsPlainOwner = !hasMention || (ownerPlain && mentionsNonBot);
          if (!isP2P && !namedOther && !nameMatchesSelf && treatAsPlainOwner) {
            const isFallbackBot = app.boundTitle === OWNER_FALLBACK_TITLE;
            if (!(ownerPlain && isFallbackBot)) {
              log(`[${app.bot}] 群内"未 @ 机器人"消息 ⇒ 仅记录不投递：${rawText.slice(0, 40)}`);
              return;
            }
            log(`[${app.bot}] 总裁消息（未 @ 机器人${mentionsNonBot ? "，但 @ 了他人" : ""}）⇒ 转投主编排席位 ${app.boundTitle}`);
          }

          // 身份路由：默认投该机器人的绑定会话；若文中点名了别的已知会话 → 投那个
          let target = { sid: app.boundSid, title: app.boundTitle, why: "机器人身份" };
          // ── NO_SPOF：@all/@全体 ⇒ 每个机器人**各自**投给自己绑定的会话（不做扩散，避免 4 倍重复）
          //    前提：四个机器人都要能收到该群消息（需各自具备 im:message.group_msg，或都被 @）
          const BROADCAST_RE = /@[_\s]*(全体|所有人|all|everyone)/i;
          const isBroadcast = BROADCAST_RE.test(text);
          const BROADCAST_INJECT = "【@all 广播 · 请务必回应】收到本条后，请用 `python3 /home/cx/dptest/tools/feishu-bridge/group-send.py \"<你的回答>\"` 把结论发到协作群；如确认无需回应，请回一句「无需回应」。\n\n";
          if (isBroadcast) {
            log(`[${app.bot}] @all 广播 ⇒ 自行接管（投给绑定会话 ${app.boundTitle}，不扩散；已附"必须回应"提示）`);
          }
          const norm = (s) => String(s ?? "").toLowerCase().replace(/[\s\-_]/g, "");
          for (const s of sessions) {
            if (s.sid === app.boundSid) continue;
            const parts = s.title.split("-").map((x) => x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
            const re = new RegExp(parts.join("\\s*[-_·]\\s*"), "i");
            if (re.test(text)) {
              // 若绑定会话标题更长（更具体），不被短标题抢走
              const selfRe = new RegExp(app.boundTitle.split("-").map((x) => x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("\\s*[-_·]\\s*"), "i");
              if (selfRe.test(text) && app.boundTitle.length > s.title.length) continue;
              target = { sid: s.sid, title: s.title, why: "文中点名" }; break;
            }
          }
          if (seenMessage(target.sid, msg.message_id)) { log(`[${app.bot}] 跳过：该群消息已投递过（message_id 去重）`); return; }
          const rec = deliver(target.sid, (isBroadcast ? BROADCAST_INJECT : "") + text, openId, { imOrigin: true, chatId: msg.chat_id ?? "",
                                                          messageId: msg.message_id ?? "", via: `MM:${app.bot}` });
          log(`[${app.bot}] ${target.why} → ${target.title}（${rec.id.slice(0, 8)}）| ${text.slice(0, 50)}`);
          // 不再往群里发"已投递"回执（控噪；QWFN/各会话的回答才是可见结果）。失败也只记日志。
          if (process.env.MM_ACK === "1") {
            try { await sendAs(app, "chat_id", msg.chat_id ?? "", `→ 已投递：${target.title}（经 ${app.bot}）`); }
            catch (e) { log(`[${app.bot}] 回执失败（忽略）：${e?.message ?? e}`); }
          }
        } catch (e) { log(`[${app.bot}] 处理异常：${e?.stack ?? e}`); }
      },
      "card.action.trigger": async (data) => {
        try {
          const v = data?.action?.value ?? data?.event?.action?.value ?? {};
          const op = data?.operator?.open_id ?? data?.event?.operator?.open_id ?? "";
          if (v?.item && (v?.op === "ccb_sign" || v?.op === "ccb_opinion")) {
            const { execFileSync } = await import("node:child_process");
            const mid = data?.context?.open_message_id ?? "card";
            const cmd = v.op === "ccb_sign"
              ? `#ccb 签字 ${v.item} ${v.verdict} ${v.note || ""}`
              : `#ccb 意见 ${v.item} ${String((data?.action?.form_value ?? {}).opinion ?? "要求重评")}`;
            execFileSync("python3", ["/home/cx/dptest/tools/feishu-bridge/ccb.py", "--handle", cmd, "--from", "总裁",
                                     "--source", "feishu-owner", "--msg-id", mid, "--open-id", op,
                                     "--operator", op, "--via", "card-callback"], { encoding: "utf8", timeout: 40000 });
            return { toast: { type: "success", content: "已处理" } };
          }
          const text = String(v.text ?? "（卡片点击）");
          deliver(app.boundSid, text, op, { via: `MM:${app.bot}:卡片`, imOrigin: true });
          return { toast: { type: "success", content: `已投递：${app.boundTitle}` } };
        } catch (e) { log(`[${app.bot}] 卡片异常：${e}`); return { toast: { type: "error", content: "处理失败" } }; }
      },
    });
    const ws = new lark.WSClient({ appId: app.appId, appSecret: app.appSecret, loggerLevel: lark.LoggerLevel.warn });
    await ws.start({ eventDispatcher: dispatcher });
    log(`[${app.bot}] 长连接已建立（绑定 ${app.boundTitle}）`);
  }
  setInterval(() => { /* keep alive */ }, 1 << 30);
}

main().catch((e) => { log(`启动失败：${e?.stack ?? e}`); process.exit(1); });
