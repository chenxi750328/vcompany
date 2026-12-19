#!/usr/bin/env node
/**
 * switch-model.mjs —— DSH GUI 会话模型批量切换（独立 Playwright，不走 daemon）
 *
 * 用法：
 *   node switch-model.mjs --target "你是陈方弦（架构师）"            # 切一个
 *   node switch-model.mjs --all                                       # 切 AG 名单
 *   node switch-model.mjs --target "..." --model "Cursor Auto"
 *
 * 策略（解决 text=Model 多匹配歧义）：
 *   候选 = 页面内所有 exact-text 匹配的可见元素；
 *   合格 = 其 8 层祖先链里也含 "Effort"（模型面板的特征）→ 点它。
 *   切完验证 = 底部选择器文本含目标模型名。
 */
import { chromium } from "playwright-core";
import fs from "node:fs";

const argv = process.argv.slice(2);
const flag = (n, d = null) => { const i = argv.indexOf(n); return i >= 0 ? argv[i + 1] : d; };
const TARGET = flag("--target");
const TARGETS = [];
{
  let i = 0;
  while ((i = argv.indexOf("--target", i)) >= 0) { TARGETS.push(argv[i + 1]); i++; }
}
const ALL = argv.includes("--all");
const MODEL = flag("--model", "Cursor Auto");
const BASE_TOKEN = fs.readFileSync("/home/cx/.dsh-02/url.txt", "utf8").trim();
const TM = BASE_TOKEN.match(/token=([A-Za-z0-9._~-]+)/);
const BASE = "http://127.0.0.1:3081/?token=" + (TM ? TM[1] : BASE_TOKEN);

const AG_LIST = [
  { name: "陈方弦", match: "你是陈方弦（架构师）" },
  { name: "陈方思", match: "你是陈方思（系统工程师）" },
  { name: "陈方端", match: "你是陈方端（系统工程师" },
  { name: "陈方锦", match: "你是陈方锦（架构师-跨项评审" },
  { name: "陈正齐", match: "你是陈正齐" },
  { name: "陈方瑟", match: "你是陈方瑟" },
  { name: "陈方筑", match: "你是陈方筑" },
  { name: "陈小六", match: "你是陈小六" },
  { name: "陈小七", match: "你是陈小七" },
];

const base = "/home/cx/.cache/ms-playwright";
const dirs = fs.readdirSync(base).filter((d) => /^chromium-\d+$/.test(d)).sort((a, b) => Number(b.split("-")[1]) - Number(a.split("-")[1]));
const EXE = `${base}/${dirs[0]}/chrome-linux64/chrome`;
const SHOT_DIR = "/home/cx/dptest/reports/browserctl";
fs.mkdirSync(SHOT_DIR, { recursive: true });
const shot = (tag) => `${SHOT_DIR}/switch-${tag}-${Date.now()}.png`;

const targets = ALL ? AG_LIST : TARGETS.map((t) => {
  const hit = AG_LIST.find((a) => a.match.startsWith(t) || t.startsWith(a.match));
  return { name: hit ? hit.name : t, match: t };
});

const browser = await chromium.launch({ executablePath: EXE, args: ["--no-sandbox", "--headless=new"] });
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await ctx.newPage();
const log = (m) => console.log("[switch]", m);

async function ensureMoreSessions() {
  for (let k = 0; k < 3; k++) {
    const more = page.getByText(/Show \d+ more sessions/i);
    if (!(await more.first().isVisible().catch(() => false))) return;
    await more.first().click({ timeout: 5000 }).catch(() => {});
    await page.waitForTimeout(600);
  }
}

async function clickVisibleExact(text, { ancestorHas = "Effort", depth = 8, loose = false } = {}) {
  const cands = page.getByText(text, { exact: true });
  const n = await cands.count();
  let fallback = -1;
  for (let i = 0; i < n; i++) {
    const el = cands.nth(i);
    const vis = await el.isVisible().catch(() => false);
    if (!vis) continue;
    if (fallback < 0) fallback = i;
    if (loose) { await el.click({ timeout: 5000 }); return i; }
    const inPanel = await el.evaluate((e) => {
      let cur = e;
      for (let d = 0; d < depth && cur; d++) {
        cur = cur.parentElement;
        if (cur && cur.innerText && cur.innerText.includes(ancestorHas)) return true;
      }
      return false;
    }).catch(() => false);
    if (inPanel) { await el.click({ timeout: 5000 }); return i; }
  }
  if (fallback >= 0) { await cands.nth(fallback).click({ timeout: 5000 }); return fallback + "(fallback)"; }
  throw new Error(`no visible exact text: ${text}`);
}

async function currentSelectorText() {
  // 底部 composer 的模型选择器文本：取 body 尾部一小段
  return await page.evaluate(() => {
    const t = document.body.innerText || "";
    return t.slice(-300);
  });
}

const results = [];
await page.goto(BASE, { waitUntil: "domcontentloaded", timeout: 60000 });
await page.getByText("New Session", { exact: true }).first().waitFor({ timeout: 30000 });
log("GUI loaded");

for (const t of targets) {
  const tag = t.name.replace(/[^\w]/g, "");
  try {
    await ensureMoreSessions();
    const sessLink = page.getByText(t.match, { exact: false }).first();
    await sessLink.waitFor({ timeout: 10000 });
    await sessLink.click({ timeout: 10000 });
    await page.waitForTimeout(2500);

    const head = await page.evaluate(() => document.body.innerText.slice(0, 500));
    const already = new RegExp(MODEL.replace(" ", "\\s"), "i").test(head);
    if (already) { results.push({ name: t.name, status: "ALREADY", detail: "header already " + MODEL }); continue; }

    // 1) 点底部模型名打开面板（当前模型名 = header 里的模型，或常见名）
    const modelName = (head.match(/Qwen3\.8 27B \(128K\)|deepseek-[a-z0-9.-]+|composer-[0-9.]+|Cursor Auto/i) || [])[0] || "Qwen3.8 27B (128K)";
    await page.screenshot({ path: shot(tag + "-before.png") });
    await clickVisibleExact(modelName, { ancestorHas: "Effort", depth: 6 });
    await page.waitForTimeout(1200);
    await page.screenshot({ path: shot(tag + "-panel.png") });

    // 2) 点面板里的 Model 行
    await clickVisibleExact("Model", { ancestorHas: "Effort", depth: 8 });
    await page.waitForTimeout(1200);
    await page.screenshot({ path: shot(tag + "-list.png") });

    // 3) 点目标模型
    await clickVisibleExact(MODEL, { ancestorHas: "Effort", depth: 10, loose: true });
    await page.waitForTimeout(1500);
    await page.screenshot({ path: shot(tag + "-after.png") });

    const tail = await currentSelectorText();
    const ok = new RegExp(MODEL.replace(" ", "\\s"), "i").test(tail);
    results.push({ name: t.name, status: ok ? "OK" : "CHECK", detail: "tail=" + JSON.stringify(tail.slice(-120)) });
  } catch (e) {
    await page.screenshot({ path: shot(tag + "-fail.png") }).catch(() => {});
    results.push({ name: t.name, status: "FAIL", detail: e.message });
  }
}

console.log(JSON.stringify(results, null, 1));
await browser.close();
