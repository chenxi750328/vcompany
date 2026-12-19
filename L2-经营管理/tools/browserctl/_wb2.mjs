import { chromium } from "playwright-core";
import fs from "node:fs";
const CHROME = "/home/cx/.cache/ms-playwright/" + fs.readdirSync("/home/cx/.cache/ms-playwright").filter(d=>/^chromium-\d+$/.test(d)).sort((a,b)=>b.split("-")[1].localeCompare(a.split("-")[1]))[0] + "/chrome-linux64/chrome";
const b = await chromium.launch({ executablePath: CHROME, args: ["--no-sandbox","--headless=new"] });
const ctx = await b.newContext({ viewport: { width: 1400, height: 950 } });
const p = await ctx.newPage();
const U = process.env.U;
await p.goto(U, { waitUntil: 'domcontentloaded', timeout: 45000 });
await p.waitForTimeout(5000);
await p.getByText('总裁工作台').first().click();
await p.waitForTimeout(3500);
const btn = p.getByRole('button', { name: '激活总裁身份' }).first();
if (await btn.count()) { await btn.click(); await p.waitForTimeout(5000); }
// 重载后重新打开面板
await p.getByText('总裁工作台').first().click();
await p.waitForTimeout(5000);
const t = await p.evaluate(() => document.body.innerText);
const tok = await p.evaluate(() => localStorage.getItem('cog_token') || '');
const id = await p.evaluate(async (tk) => (await fetch('http://127.0.0.1:8300/api/identity', { headers: { 'X-Cog-Token': tk } })).json(), tok);
console.log('IDENTITY(带 token):', JSON.stringify(id));
console.log('页面有裁决控件:', /裁决：|同意|驳回/.test(t), '| 仍有只读标记:', t.includes('仅总裁可裁决'));
console.log('页面片段:', t.slice(t.indexOf('需总裁处理'), t.indexOf('需总裁处理')+300).replace(/\n/g,' | '));
await b.close();
