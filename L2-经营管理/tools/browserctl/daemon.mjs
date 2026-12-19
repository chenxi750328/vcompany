#!/usr/bin/env node
/**
 * browserctl daemon —— 本机自建浏览器工具（借鉴 BrowserSkill 的三层结构）
 *
 * 架构：ctl.mjs(CLI) ──HTTP──► daemon.mjs(playwright-core 常驻 Chromium)
 * 借鉴点：daemon 常驻 + 会话所有权（插件只能看到自己创建的 session）+
 *          lazy 启动 + 可恢复的 session journal（见 journal.jsonl）。
 *
 * 复算：node tools/browserctl/ctl.mjs open http://127.0.0.1:8300
 */
import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright-core";

// 探测一个真实存在的完整 chrome 二进制（版本号会随 playwright 升级漂移；
// 不要用 chromium_headless_shell —— 它渲染 SPA 容易白屏）。
function findChrome() {
  if (process.env.BROWSERCTL_CHROME && fs.existsSync(process.env.BROWSERCTL_CHROME))
    return process.env.BROWSERCTL_CHROME;
  const base = "/home/cx/.cache/ms-playwright";
  try {
    const dirs = fs.readdirSync(base)
      .filter((d) => /^chromium-\d+$/.test(d))
      .sort((a, b) => Number(b.split("-")[1]) - Number(a.split("-")[1])); // 新版本优先
    for (const d of dirs) {
      const c = `${base}/${d}/chrome-linux64/chrome`;
      if (fs.existsSync(c)) return c;
    }
  } catch (_e) { /* fallthrough */ }
  return "/home/cx/.cache/ms-playwright/chromium-1234/chrome-linux64/chrome";
}
const CHROME = findChrome();
const PORT = Number(process.env.BROWSERCTL_PORT || 53100);
const HOME = process.env.BROWSERCTL_HOME || "/home/cx/dptest/reports/browserctl";
const JOURNAL = path.join(HOME, "journal.jsonl");
// 持久 profile：cookie/localStorage 落盘，daemon 重启不再丢登录态
// （2026-11-24 总裁批评「老是让我登录」——launch() 每重启一次 cookie 全丢的根因修复）
const PROFILE = process.env.BROWSERCTL_PROFILE || path.join(HOME, "chrome-profile");
const MAX_TEXT = Number(process.env.BROWSERCTL_MAX_TEXT || 6000);

fs.mkdirSync(HOME, { recursive: true });

let browser = null;
const sessions = new Map();   // id -> { page, url, createdAt, owner }

function journal(event, data) {
  try {
    fs.appendFileSync(JOURNAL, JSON.stringify({ ts: Date.now(), event, ...data }) + "\n");
  } catch (_e) { /* journal 失败不影响主流程 */ }
}

async function ensureBrowser() {
  if (browser) return browser;
  fs.mkdirSync(PROFILE, { recursive: true });
  // launchPersistentContext（替代 chromium.launch）：返回 BrowserContext，
  // 同样有 newPage()/close()，对上层 sessions 逻辑透明。
  browser = await chromium.launchPersistentContext(PROFILE, {
    executablePath: CHROME,
    args: ["--no-sandbox", "--headless=new"],
  });
  journal("browser_launch", { executablePath: CHROME, profile: PROFILE, persistent: true });
  return browser;
}

async function readPage(page) {
  const title = await page.title();
  const url = page.url();
  const text = await page.evaluate(() => document.body.innerText || "");
  const elements = await page.evaluate(() => {
    const out = [];
    for (const el of document.querySelectorAll("a,button,input,select,textarea")) {
      const label = (el.innerText || el.value || el.getAttribute("aria-label") || "").trim();
      if (!label && el.tagName === "A" && !el.href) continue;
      out.push({
        tag: el.tagName.toLowerCase(),
        label: label.slice(0, 120),
        href: el.getAttribute("href") || undefined,
        id: el.id || undefined,
        name: el.getAttribute("name") || undefined,
      });
      if (out.length >= 200) break;
    }
    return out;
  });
  return {
    url, title,
    text: text.length > MAX_TEXT ? text.slice(0, MAX_TEXT) + `…(截断，共 ${text.length} 字符)` : text,
    elements,
  };
}

const server = http.createServer(async (req, res) => {
  const send = (code, obj) => {
    res.writeHead(code, { "Content-Type": "application/json" });
    res.end(JSON.stringify(obj));
  };
  let raw = "";
  if (req.method === "POST") {
    raw = await new Promise((resolve) => {
      let acc = "";
      req.on("data", (c) => (acc += c));
      req.on("end", () => resolve(acc));
    });
  }
  let body = {};
  try { body = raw ? JSON.parse(raw) : {}; } catch (e) { return send(400, { error: "bad json" }); }

  try {
    const u = req.url.split("?")[0];
    if (u === "/health") return send(200, { ok: true, sessions: sessions.size, browser: Boolean(browser) });

    if (u === "/session/start") {
      const b = await ensureBrowser();
      const page = await b.newPage();
      const id = "s" + Math.random().toString(36).slice(2, 10);
      const sess = { page, url: "about:blank", createdAt: Date.now(), logs: [], net: [] };
      page.on("console", (m) => {
        try { if (sess.logs.length < 300) sess.logs.push({ type: m.type(), text: m.text().slice(0, 300) }); } catch (_e) { /* never throw in handler */ }
      });
      // 未捕获异常 / 页面 JS 报错 —— QWFN 漏掉的通道之一
      page.on("pageerror", (e) => {
        try { if (sess.logs.length < 300) sess.logs.push({ type: "pageerror", text: String(e.message || e).slice(0, 300) }); } catch (_e) { /* */ }
      });
      page.on("response", (r) => {
        try { if (sess.net.length < 300) sess.net.push({ url: r.url(), status: r.status(), type: r.request().resourceType() }); } catch (_e) { /* */ }
      });
      // 请求直接失败（ERR_CONNECTION_REFUSED 等）—— 正是这次红字的真因，之前完全没抓。
      // 注意：requestfailed 的回调参数就是 Request 本身（不是 Response），直接用 r.resourceType()。
      page.on("requestfailed", (r) => {
        try {
          if (sess.net.length < 300) sess.net.push({ url: r.url(), status: 0, failed: (r.failure() && r.failure().errorText) || "failed", type: r.resourceType() });
        } catch (_e) { /* 事件回调不得抛，否则整个 daemon 崩 */ }
      });
      sessions.set(id, sess);
      journal("session_start", { session: id });
      return send(200, { session: id, url: "about:blank" });
    }

    if (u === "/session/list") {
      return send(200, { sessions: [...sessions.keys()] });
    }

    if (u === "/session/stop") {
      const s = sessions.get(body.session);
      if (!s) return send(404, { error: "session not owned by this daemon", session: body.session });
      await s.page.close().catch(() => {});
      sessions.delete(body.session);
      journal("session_stop", { session: body.session });
      return send(200, { session: body.session, closed: true });
    }

    const s = sessions.get(body.session);
    if (!s) return send(404, { error: "session not owned by this daemon", session: body.session });

    switch (u) {
      case "/page/navigate": {
        await s.page.goto(body.url, { waitUntil: body.waitUntil || "networkidle", timeout: body.timeoutMs || 30000 });
        s.url = s.page.url();
        journal("navigate", { session: body.session, url: s.url });
        return send(200, { session: body.session, ...await readPage(s.page) });
      }
      case "/page/read":
        return send(200, { session: body.session, ...await readPage(s.page) });
      case "/page/screenshot": {
        const out = body.out || path.join(HOME, `shot-${Date.now()}.png`);
        await s.page.screenshot({ path: out, fullPage: Boolean(body.full) });
        journal("screenshot", { session: body.session, out });
        return send(200, { session: body.session, out });
      }
      case "/page/click": {
        await s.page.click(body.selector, { timeout: body.timeoutMs || 10000 });
        journal("click", { session: body.session, selector: body.selector });
        return send(200, { session: body.session, clicked: body.selector, ...await readPage(s.page) });
      }
      case "/page/fill": {
        await s.page.fill(body.selector, String(body.text ?? ""), { timeout: body.timeoutMs || 10000 });
        journal("fill", { session: body.session, selector: body.selector });
        return send(200, { session: body.session, filled: body.selector });
      }
      case "/page/eval": {
        // 2026-12-04：在页面上下文里跑一段 JS（用于验证「按钮发出的请求到底带没带凭据」之类
        // 只有浏览器里才看得见的事——curl 替代不了）。只用于本机排查，返回值按 JSON 安全序列化。
        let out;
        try {
          out = await s.page.evaluate(String(body.js || ""));
        } catch (e) {
          return send(500, { session: body.session, error: String((e && e.message) || e) });
        }
        journal("eval", { session: body.session, js: String(body.js || "").slice(0, 200) });
        return send(200, { session: body.session, result: out === undefined ? null : out });
      }
      case "/page/count": {
        // 元素存在性判定：文本提取有 MAX_TEXT 上限（默认 6000 字），
        // 拿被截断的文本判"卡在不在页面上"会漏掉长页深处的卡（2026-11-21 TSK-DEC-0373 假阴性）。
        const n = await s.page.evaluate(
          (sel) => { try { return document.querySelectorAll(sel).length; } catch (e) { return -1; } },
          String(body.selector || "")
        );
        journal("count", { session: body.session, selector: body.selector, count: n });
        return send(200, { session: body.session, selector: body.selector, count: n });
      }
      case "/page/console":
        return send(200, { session: body.session, logs: s.logs });
      case "/page/network":
        return send(200, { session: body.session, requests: s.net });
      default:
        return send(404, { error: "unknown endpoint" });
    }
  } catch (e) {
    return send(500, { error: String(e.message || e) });
  }
});

server.listen(PORT, "127.0.0.1", () => {
  journal("daemon_listen", { port: PORT });
  process.stderr.write(`browserctl daemon listening on http://127.0.0.1:${PORT}\n`);
});

process.on("SIGTERM", async () => {
  for (const s of sessions.values()) await s.page.close().catch(() => {});
  if (browser) await browser.close().catch(() => {});
  journal("daemon_shutdown", {});
  process.exit(0);
});
