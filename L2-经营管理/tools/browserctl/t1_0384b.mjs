import { chromium } from "playwright-core";
import fs from "node:fs";
const DSH = fs.readFileSync("/home/cx/.dsh-02/url.txt","utf8").trim();
const b = await chromium.launch({ executablePath: "/home/cx/.cache/ms-playwright/chromium-1234/chrome-linux64/chrome", headless: true, args:["--no-sandbox"] });
const p = await (await b.newContext({viewport:{width:1700,height:1200}})).newPage();
await p.goto(DSH,{waitUntil:"domcontentloaded"}); await p.waitForTimeout(2500);
await p.locator("text=资源看板").first().click(); await p.waitForTimeout(3000);
const t=await p.evaluate(()=>document.body.innerText);
for (const kw of ["基础设施","snapshot","资源看板","Token 用量"]) console.log(kw, t.includes(kw));
console.log("HEAD:", t.replace(/\s+/g," ").slice(0,400));
// 页面内直接 fetch 验证 API 可达
const r=await p.evaluate(async()=>{const x=await fetch("http://127.0.0.1:8300/api/infra-health");const j=await x.json();return {s:x.status,ts:j.ts,stale:j.stale,res:Object.keys(j.resources||{})};});
console.log("API:", JSON.stringify(r));
await b.close();
