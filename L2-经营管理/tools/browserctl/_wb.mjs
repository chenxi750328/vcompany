import { chromium } from "playwright-core";
import fs from "node:fs";
const CHROME = "/home/cx/.cache/ms-playwright/" + fs.readdirSync("/home/cx/.cache/ms-playwright").filter(d=>/^chromium-\d+$/.test(d)).sort((a,b)=>b.split("-")[1].localeCompare(a.split("-")[1]))[0] + "/chrome-linux64/chrome";
const b = await chromium.launch({ executablePath: CHROME, args: ["--no-sandbox","--headless=new"] });
const p = await b.newPage({ viewport: { width: 1400, height: 950 } });
const errs = []; p.on('pageerror', e => errs.push(String(e)));
await p.goto(process.env.U, { waitUntil: 'domcontentloaded', timeout: 45000 });
await p.waitForTimeout(6000);
await p.getByText('总裁工作台').first().click();
await p.waitForTimeout(4000);
let t = await p.evaluate(() => document.body.innerText);
console.log('STEP1 有激活按钮:', t.includes('激活总裁身份'), '| 仍只读:', t.includes('仅总裁可裁决'));
const btn = p.getByRole('button', { name: '激活总裁身份' }).first();
if (await btn.count()) {
  await btn.click();
  await p.waitForTimeout(6000);
  const t2 = await p.evaluate(() => document.body.innerText);
  console.log('STEP2 重载后有裁决控件:', /裁决：|同意|驳回/.test(t2), '| 仍只读:', t2.includes('仅总裁可裁决'));
  console.log('TOKEN长度:', await p.evaluate(() => (localStorage.getItem('cog_token')||'').length));
}
const id = await p.evaluate(async () => (await fetch('http://127.0.0.1:8300/api/identity', {headers: {}})).json());
console.log('IDENTITY(无头带token):', JSON.stringify(id));
console.log('PAGEERRORS:', errs.slice(0,3).join(' | ') || 'none');
await b.close();
