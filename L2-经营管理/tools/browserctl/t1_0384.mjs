import { chromium } from "playwright-core";
import fs from "node:fs";
const DSH = fs.readFileSync("/home/cx/.dsh-02/url.txt","utf8").trim();
const b = await chromium.launch({ executablePath: "/home/cx/.cache/ms-playwright/chromium-1234/chrome-linux64/chrome", headless: true, args:["--no-sandbox"] });
const p = await (await b.newContext({viewport:{width:1700,height:1200}})).newPage();
await p.goto(DSH,{waitUntil:"domcontentloaded"}); await p.waitForTimeout(2500);
await p.locator("text=资源看板").first().click(); await p.waitForTimeout(3000);
async function grab(){ const t=await p.evaluate(()=>document.body.innerText); const i=t.indexOf("基础设施健康"); return i<0? "" : t.slice(i, i+700).replace(/\s+/g," "); }
console.log("FRESH:", await grab());
await p.screenshot({path:"/home/cx/dptest/reports/evidence/TSK-DEL-0384/board-fresh.png", fullPage:false});
await b.close();
