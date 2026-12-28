import { chromium } from "playwright-core";
import fs from "node:fs";
const DSH = fs.readFileSync("/home/cx/.dsh-02/url.txt","utf8").trim();
const b = await chromium.launch({ executablePath: "/home/cx/.cache/ms-playwright/chromium-1234/chrome-linux64/chrome", headless: true, args:["--no-sandbox"] });
const p = await (await b.newContext()).newPage();
const all=[]; const cons=[];
p.on("request", r=>{ if(/8300|identity/.test(r.url())) all.push({m:r.method(),u:r.url(),t:!!r.headers()["x-cog-token"]}); });
p.on("console", m=>cons.push(m.type()+": "+m.text()));
p.on("pageerror", e=>cons.push("PAGEERROR: "+e.message));
await p.goto(DSH,{waitUntil:"domcontentloaded"}); await p.waitForTimeout(3000);
const urls = await p.evaluate(()=>Array.from(document.querySelectorAll('script')).map(s=>s.src));
console.log("SCRIPTS:",JSON.stringify(urls.filter(u=>/client|plugin|vcompany/i.test(u)).slice(0,10)));
console.log("IDENTITY_REQS_BOOT:",JSON.stringify(all));
// 找总裁工作台按钮并点击（侧栏）
const btn = p.locator('text=总裁工作台').first();
console.log("btn count", await btn.count());
if(await btn.count()){ await btn.click(); await p.waitForTimeout(3000); }
console.log("IDENTITY_REQS_AFTER_CLICK:",JSON.stringify(all));
console.log("CONSOLE:",JSON.stringify(cons.slice(-15)));
// 直接页面内 fetch 测试
const r = await p.evaluate(async()=>{ try{ const x=await fetch("http://127.0.0.1:8300/api/identity"); return {status:x.status, body:await x.text()}; }catch(e){ return {err:String(e)}; } });
console.log("INPAGE_FETCH:",JSON.stringify(r));
await b.close();
