import { chromium } from "playwright-core";
import fs from "node:fs";
const TOK = fs.readFileSync(process.env.HOME + "/.config/cog/web-token", "utf8").trim();
const DSH_URL = fs.readFileSync("/home/cx/.dsh-02/url.txt", "utf8").trim();
const browser = await chromium.launch({ executablePath: "/home/cx/.cache/ms-playwright/chromium-1234/chrome-linux64/chrome", headless: true, args: ["--no-sandbox"] });
const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
const page = await ctx.newPage();
const reqs = []; const logs = [];
page.on("request", r => { if (r.url().includes("/api/identity")) reqs.push({ url: r.url(), hdr: r.headers() }); });
page.on("console", m => logs.push(m.type() + ": " + m.text()));
await page.goto(DSH_URL, { waitUntil: "domcontentloaded", timeout: 60000 });
await page.waitForTimeout(4000);
// 找总裁工作台入口
async function bodyText() { return (await page.evaluate(() => document.body.innerText)).replace(/\s+/g, " "); }
const t0 = await bodyText();
console.log("BOOT_TEXT_HEAD:", t0.slice(0, 300));
// 打开工作台（若侧栏有入口）
for (const label of ["总裁工作台", "工作台"]) {
  const loc = page.getByText(label, { exact: false }).first();
  if (await loc.count()) { try { await loc.click({ timeout: 3000 }); await page.waitForTimeout(2500); break; } catch (e) {} }
}
let before = await bodyText();
console.log("BEFORE_TOKEN_IDENTITY_REQS:", JSON.stringify(reqs.map(r => r.hdr["x-cog-token"] ? "HAS_TOKEN" : "NO_TOKEN")));
console.log("BEFORE_HAS_READONLY:", before.includes("仅总裁可裁决"));
// 写入 token 后刷新
await page.evaluate((t) => localStorage.setItem("cog_token", t), TOK);
reqs.length = 0;
await page.reload({ waitUntil: "domcontentloaded", timeout: 60000 });
await page.waitForTimeout(5000);
for (const label of ["总裁工作台", "工作台"]) {
  const loc = page.getByText(label, { exact: false }).first();
  if (await loc.count()) { try { await loc.click({ timeout: 3000 }); await page.waitForTimeout(2500); break; } catch (e) {} }
}
const after = await bodyText();
console.log("AFTER_IDENTITY_REQS:", JSON.stringify(reqs.map(r => r.hdr["x-cog-token"] ? "HAS_TOKEN" : "NO_TOKEN")));
console.log("AFTER_HAS_READONLY:", after.includes("仅总裁可裁决"));
console.log("AFTER_HAS_BTN:", after.includes("裁决") || after.includes("通过") || after.includes("驳回"));
await page.screenshot({ path: "/tmp/t2_0387_after.png", fullPage: false });
console.log("AFTER_TEXT:", after.slice(0, 600));
fs.writeFileSync("/tmp/t2_0387_console.json", JSON.stringify({ logs: logs.slice(-40) }, null, 1));
await browser.close();
