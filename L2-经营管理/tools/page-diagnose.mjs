#!/usr/bin/env node
/**
 * page-diagnose.mjs —— 一键"看页面到底报什么错"（给 AG 用，替代手搓 browserctl/playwright）
 *
 * 为什么存在：QWFN1010 2026-10-15 排查总裁工作台红字时，browserctl 会话所有权有 bug
 *   （open 与 shot 落到不同 session ⇒ 永远截白纸），而手写 playwright 又连踩 5 个坑
 *   （Cannot find module 'playwright' / CJS 具名导入 / chrome 二进制路径错 / headless-shell 缺失）。
 *   本工具把这些坑一次性封死：单会话贯穿、固定可用的 Chrome 二进制、同时抓 console/pageerror/requestfailed。
 *
 * 用法：
 *   node tools/page-diagnose.mjs <url> [--click "总裁工作台"] [--shot /tmp/x.png] [--wait 3000] [--json]
 *   url 省略或为 "dsh" ⇒ 读 /home/cx/.dsh-02/url.txt（带 token 的 DSH Web）
 *
 * 退出码：有红字/网络失败/页面错误 ⇒ 2；导航失败 ⇒ 1；干净 ⇒ 0
 */
import fs from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);

// —— 坑 1/2：playwright-core 是 CJS，用 require 拿默认导出，不写具名 import ——
function loadChromium() {
  for (const p of [
    "/home/cx/dptest/tools/ui-test/node_modules/playwright-core",
    "/home/cx/dptest/tools/browserctl/node_modules/playwright-core",
    "playwright-core",
  ]) {
    try { return require(p).chromium; } catch { /* try next */ }
  }
  throw new Error("找不到 playwright-core（装在 tools/ui-test 或 tools/browserctl 下）");
}

// —— 坑 3/4：优先用完整 chrome（非 headless-shell），路径按实际已下载版本探测 ——
function findChrome() {
  if (process.env.BROWSERCTL_CHROME && fs.existsSync(process.env.BROWSERCTL_CHROME))
    return process.env.BROWSERCTL_CHROME;
  const glob = "/home/cx/.cache/ms-playwright";
  try {
    for (const d of fs.readdirSync(glob)) {
      if (!d.startsWith("chromium-")) continue; // 完整 chrome，不要 chromium_headless_shell
      const c = `${glob}/${d}/chrome-linux64/chrome`;
      if (fs.existsSync(c)) return c;
    }
  } catch { /* fallthrough */ }
  return undefined; // 交给 playwright 默认（可能失败，但会报清楚）
}

function parseArgs(argv) {
  const a = { url: null, click: null, shot: null, wait: 3000, json: false };
  const rest = [];
  for (let i = 0; i < argv.length; i++) {
    const t = argv[i];
    if (t === "--click") a.click = argv[++i];
    else if (t === "--shot") a.shot = argv[++i];
    else if (t === "--wait") a.wait = Number(argv[++i]);
    else if (t === "--json") a.json = true;
    else rest.push(t);
  }
  a.url = rest[0] || "dsh";
  return a;
}

function resolveUrl(u) {
  if (!u || u === "dsh") return fs.readFileSync("/home/cx/.dsh-02/url.txt", "utf8").trim();
  return u;
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const url = resolveUrl(args.url);
  const chromium = loadChromium();
  const exe = findChrome();

  const result = {
    url: url.replace(/token=[^&]+/, "token=***"),
    chrome: exe || "(playwright default)",
    navStatus: null, title: null, clicked: null,
    redText: [], errKeywordText: [], consoleErrors: [], pageErrors: [], networkFailures: [],
    shot: null, verdict: "unknown",
  };

  const browser = await chromium.launch({
    executablePath: exe, headless: true,
    args: ["--no-sandbox", "--headless=new", "--disable-dev-shm-usage"],
  });
  try {
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, ignoreHTTPSErrors: true });
    // —— 关键：同一个 page 贯穿 open→click→shot，不像 browderctl 那样分裂会话 ——
    const page = await ctx.newPage();
    const cErr = [], pErr = [], netFail = [];
    page.on("console", (m) => { if (m.type() === "error") cErr.push(m.text().slice(0, 300)); });
    page.on("pageerror", (e) => pErr.push(String(e.message || e).slice(0, 300)));
    page.on("requestfailed", (r) => netFail.push(`${r.failure()?.errorText || "failed"} ${r.url()}`));
    page.on("response", (r) => { if (r.status() >= 400) netFail.push(`HTTP ${r.status()} ${r.url()}`); });

    const resp = await page.goto(url, { waitUntil: "networkidle", timeout: 45000 }).catch((e) => { throw new Error("导航失败: " + e.message); });
    result.navStatus = resp && resp.status();
    await page.waitForTimeout(1500);
    result.title = await page.title();

    if (args.click) {
      const el = page.locator(`text=${args.click}`).first();
      if (await el.count().catch(() => 0)) {
        await el.click({ timeout: 5000 }).catch(() => {});
        result.clicked = args.click;
        await page.waitForTimeout(args.wait);
      } else {
        result.clicked = `!! 未找到入口「${args.click}」`;
      }
    }

    // 抓红色文字（叶子节点、红色系前景色）
    result.redText = await page.evaluate(() => {
      const out = new Set();
      for (const el of document.querySelectorAll("*")) {
        if (el.children.length) continue;
        const t = (el.innerText || "").trim();
        if (!t || t.length > 300) continue;
        const m = getComputedStyle(el).color.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/);
        if (m && +m[1] > 140 && +m[2] < 110 && +m[3] < 110) out.add(t);
      }
      return [...out];
    });
    // 抓含错误关键词的叶子文本
    result.errKeywordText = await page.evaluate(() => {
      const out = new Set();
      for (const el of document.querySelectorAll("*")) {
        if (el.children.length) continue;
        const t = (el.innerText || "").trim();
        if (t && t.length < 250 && /ERR|错误|失败|无法|不可达|Failed|offline|断开|500|refused/i.test(t)) out.add(t);
      }
      return [...out].slice(0, 40);
    });

    result.consoleErrors = [...new Set(cErr)].slice(0, 30);
    result.pageErrors = [...new Set(pErr)].slice(0, 30);
    result.networkFailures = [...new Set(netFail)].slice(0, 40);

    const shotPath = args.shot || `/home/cx/dptest/reports/browserctl/diagnose-${Date.now()}.png`;
    await page.screenshot({ path: shotPath, fullPage: true }).catch(() => {});
    result.shot = shotPath;

    const bad = result.redText.length || result.networkFailures.length || result.pageErrors.length;
    result.verdict = bad ? "FOUND_ERRORS" : "CLEAN";
  } finally {
    await browser.close();
  }

  if (args.json) { console.log(JSON.stringify(result, null, 2)); }
  else {
    console.log(`URL: ${result.url}`);
    console.log(`chrome: ${result.chrome}`);
    console.log(`nav: HTTP ${result.navStatus} | title: ${result.title} | clicked: ${result.clicked}`);
    console.log(`\n=== 红色/错误文字 ===\n` + (result.redText.join("\n") || "(无)"));
    console.log(`\n=== 错误关键词文字 ===\n` + (result.errKeywordText.join("\n") || "(无)"));
    console.log(`\n=== console errors ===\n` + (result.consoleErrors.join("\n") || "(无)"));
    console.log(`\n=== page errors ===\n` + (result.pageErrors.join("\n") || "(无)"));
    console.log(`\n=== 网络失败 ===\n` + (result.networkFailures.join("\n") || "(无)"));
    console.log(`\nshot: ${result.shot}`);
    console.log(`verdict: ${result.verdict}`);
  }
  process.exit(result.verdict === "FOUND_ERRORS" ? 2 : (result.navStatus ? 0 : 1));
}

main().catch((e) => { console.error("FATAL", e.message); process.exit(1); });
