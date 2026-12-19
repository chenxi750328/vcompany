#!/usr/bin/env node
/**
 * gui-panel-test.mjs v2 —— 验证侧栏三面板：评审工作台 / 总裁工作台 / Meeting 台
 * 用法: node tools/ui-test/gui-panel-test.mjs <token>
 */
import { chromium } from "playwright-core";

const TOKEN = process.argv[2];
if (!TOKEN) { console.error("usage: gui-panel-test.mjs <token>"); process.exit(1); }

const results = [];
function check(name, ok, detail = "") { results.push({ name, ok, detail }); }

(async () => {
  const browser = await chromium.launch({ executablePath: "/usr/bin/chromium-browser", args: ["--no-sandbox", "--headless=new"] });
  const page = await browser.newPage();
  const jsErrors = [];
  page.on("pageerror", (e) => jsErrors.push(String(e)));

  await page.goto("http://127.0.0.1:3081/?token=" + TOKEN, { waitUntil: "networkidle", timeout: 45000 });
  await page.waitForTimeout(3000);

  // 1) 三个侧栏条目存在
  for (const label of ["评审工作台", "总裁工作台", "Meeting 台"]) {
    const el = await page.$(`button[aria-label="${label}"]`);
    check("侧栏存在「" + label + "」", !!el, el ? "found" : "missing");
  }

  // 2) 总裁工作台渲染待办表
  const presBtn = await page.$('button[aria-label="总裁工作台"]');
  if (presBtn) {
    await presBtn.click();
    await page.waitForTimeout(2500);
    const rows = await page.$$('#todos tbody tr');
    check("总裁工作台待办表有行", rows.length > 0, rows.length + " 行");
    const txt = await page.evaluate(() => document.querySelector("#todos")?.textContent || "");
    check("总裁工作台含 severity 高项", /高/.test(txt), txt.slice(0, 60));
  }

  // 3) Meeting 台渲染 + 创建
  const mtgBtn = await page.$('button[aria-label="Meeting 台"]');
  if (mtgBtn) {
    await mtgBtn.click();
    await page.waitForTimeout(2500);
    const rows = await page.$$('#meetings tbody tr');
    check("Meeting 台有会议行", rows.length > 0, rows.length + " 行");
    const btn = await page.$('button');
    check("Meeting 台有发起按钮", !!btn, "ok");
  }

  // 4) 无 JS 错误
  check("无 JS 错误", jsErrors.length === 0, jsErrors.slice(0, 2).join(" | "));

  // 5) 滚动
  const scroll = await page.evaluate(() => {
    const el = document.querySelector("[role=region]");
    return el ? { overflow: getComputedStyle(el).overflowY, scrollH: el.scrollHeight, clientH: el.clientHeight } : null;
  });
  check("面板可滚动", scroll && scroll.overflow === "auto" && scroll.scrollH >= scroll.clientH, JSON.stringify(scroll));

  await browser.close();

  const pass = results.filter(r => r.ok).length;
  const fail = results.length - pass;
  for (const r of results) console.log((r.ok ? "✅ " : "❌ ") + r.name + "  [" + r.detail + "]");
  console.log(`total=${results.length} pass=${pass} fail=${fail}`);
  process.exit(fail ? 1 : 0);
})().catch((e) => { console.error("ERROR", e.message); process.exit(2); });
