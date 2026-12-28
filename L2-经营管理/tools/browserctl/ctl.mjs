#!/usr/bin/env node
/**
 * browserctl CLI —— 与 bsk 同构：CLI 调用常驻 daemon，JSON 输出。
 *
 * 复算：
 *   node tools/browserctl/ctl.mjs open http://127.0.0.1:8300
 *   node tools/browserctl/ctl.mjs read --session <id>
 *   node tools/browserctl/ctl.mjs shot --session <id> --out /tmp/x.png --full
 *   node tools/browserctl/ctl.mjs click --session <id> --selector "h2"
 *   node tools/browserctl/ctl.mjs stop --session <id>
 */
import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { spawn } from "node:child_process";

const PORT = Number(process.env.BROWSERCTL_PORT || 53100);
const DAEMON = "/home/cx/dptest/tools/browserctl/daemon.mjs";
const HOME = process.env.BROWSERCTL_HOME || "/home/cx/dptest/reports/browserctl";
// 粘性"当前会话"：open 建的 session 落盘，后续 read/shot/click 默认复用同一个 page。
// 这是修 QWFN 白屏的关键 —— 之前每条命令各建新 session，open 与 shot 永远不在同一页。
const CUR = path.join(HOME, ".current-session");
function readCur() { try { return fs.readFileSync(CUR, "utf8").trim() || null; } catch { return null; } }
function writeCur(id) { try { fs.mkdirSync(HOME, { recursive: true }); fs.writeFileSync(CUR, id || ""); } catch { /* ignore */ } }

// 本机 daemon 必须直连 —— 环境里有 HTTP_PROXY/ALL_PROXY（172.28.16.1:7890）会劫持
// 对 127.0.0.1 的请求，返回代理错误页而不是 daemon JSON（QWFN 连不上 daemon 的隐藏原因）。
// 用独立 agent（不读 env 代理）并显式 host/port，彻底绕开代理。
const localAgent = new http.Agent({ keepAlive: false });
function post(pathname, body) {
  return new Promise((resolve, reject) => {
    const data = JSON.stringify(body || {});
    const req = http.request(
      { host: "127.0.0.1", port: PORT, path: pathname, method: "POST", agent: localAgent,
        headers: { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(data) } },
      (res) => {
        let out = "";
        res.on("data", (c) => (out += c));
        res.on("end", () => { try { resolve(JSON.parse(out)); } catch { resolve({ raw: out, status: res.statusCode }); } });
      }
    );
    req.on("error", reject);
    req.write(data);
    req.end();
  });
}

async function ensureDaemon() {
  try {
    const r = await post("/health", {});
    if (r.ok) return r;
  } catch (_e) { /* not running */ }
  const child = spawn("node", [DAEMON], { detached: true, stdio: "ignore" });
  child.unref();
  for (let i = 0; i < 40; i++) {
    await new Promise((r) => setTimeout(r, 250));
    try {
      const r = await post("/health", {});
      if (r.ok) return r;
    } catch (_e) { /* keep waiting */ }
  }
  throw new Error("daemon 启动失败（复算：node " + DAEMON + "）");
}

const argv = process.argv.slice(2);
const cmd = argv[0];
const flag = (name, def = null) => {
  const i = argv.indexOf("--" + name);
  return i >= 0 ? argv[i + 1] : def;
};

// 确保有一个活着的会话 id：优先用显式 --session，否则用粘性 .current-session；
// 若该 session 在 daemon 里已不存在（daemon 重启过），自动新建并落盘。
async function ensureSession(explicit) {
  const live = await post("/session/list", {}).catch(() => ({ sessions: [] }));
  const alive = new Set(live.sessions || []);
  let id = explicit || readCur();
  if (id && alive.has(id)) return id;
  const s = await post("/session/start", {});
  writeCur(s.session);
  if (id && !alive.has(id)) console.error(`旧 session ${id} 已失效（daemon 重启？），新建:`, s.session);
  else console.error("新建 session:", s.session);
  return s.session;
}

(async () => {
  if (cmd === "health") { console.log(JSON.stringify(await ensureDaemon())); return; }
  await ensureDaemon();
  const explicit = flag("session");

  if (cmd === "list") { console.log(JSON.stringify(await post("/session/list", {}), null, 1)); return; }
  if (cmd === "start") { const s = await post("/session/start", {}); writeCur(s.session); console.log(JSON.stringify(s)); return; }

  // 所有页面操作统一走粘性会话（open/read/shot/click/fill/console/network/stop）
  const pageCmds = {
    open: ["/page/navigate", (sid) => ({ session: sid, url: argv[1], waitUntil: flag("wait", "networkidle"), timeoutMs: Number(flag("timeout", 30000)) })],
    read: ["/page/read", (sid) => ({ session: sid })],
    shot: ["/page/screenshot", (sid) => ({ session: sid, out: flag("out"), full: argv.includes("--full") })],
    click: ["/page/click", (sid) => ({ session: sid, selector: flag("selector") })],
    fill: ["/page/fill", (sid) => ({ session: sid, selector: flag("selector"), text: flag("text") })],
    eval: ["/page/eval", (sid) => ({ session: sid, js: argv.slice(2).filter((a) => !a.startsWith("--") && argv[argv.indexOf(a) - 1] !== "--session" && argv[argv.indexOf(a) - 1] !== "--out").join(" ") })],
    count: ["/page/count", (sid) => ({ session: sid, selector: flag("selector") })],
    console: ["/page/console", (sid) => ({ session: sid })],
    network: ["/page/network", (sid) => ({ session: sid })],
    stop: ["/session/stop", (sid) => ({ session: sid })],
  };
  if (!pageCmds[cmd]) { console.log("用法: health|start|list|open|read|count|shot|click|fill|eval|console|network|stop  [--session <id>] [--selector ..] [--text ..] [--out ..] [--full] [--] <js>"); return; }

  const sid = await ensureSession(explicit);
  const [endpoint, mk] = pageCmds[cmd];
  const out = await post(endpoint, mk(sid));
  if (cmd === "stop") writeCur("");   // 关了就清粘性
  // 输出截断必须保持 JSON 可解析：老写法 slice(0,4000) 会把 JSON 切半，
  // 调用方（tools/board-verify.py）解析失败后退化成"原始文本"，
  // 拿 4KB 残页去判"卡在不在页面上" ⇒ 假阴性（2026-11-21 实证：48 张卡只判了前 4KB）。
  // 规则：--full ⇒ 全文；默认 ⇒ 压缩 text/elements 后仍超限，则输出**合法**的 truncated 信封，
  //       让调用方明确知道"没拿到全量"，而不是拿到半截 JSON 去猜。
  if (argv.includes("--full")) {
    console.log(JSON.stringify(out, null, 1));
  } else {
    const t = JSON.parse(JSON.stringify(out));
    if (typeof t.text === "string" && t.text.length > 1500) t.text = t.text.slice(0, 1500) + "…（截断，用 --full 取全文）";
    if (Array.isArray(t.elements) && t.elements.length > 40) t.elements = t.elements.slice(0, 40);
    let s = JSON.stringify(t, null, 1);
    if (s.length > 4000) s = JSON.stringify(t);
    if (s.length > 4000) {
      s = JSON.stringify({
        truncated: true,
        bytes: s.length,
        hint: "输出超 4000 字符未打印；需要全文请加 --full",
        text_chars: typeof out.text === "string" ? out.text.length : null,
      }, null, 1);
    }
    console.log(s);
  }
})().catch((e) => { console.error("error:", e.message); process.exit(1); });
