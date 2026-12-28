import { chromium } from "playwright-core";
import fs from "node:fs";
const CHROME = "/home/cx/.cache/ms-playwright/" + fs.readdirSync("/home/cx/.cache/ms-playwright").filter(d=>/^chromium-\d+$/.test(d)).sort((a,b)=>b.split("-")[1].localeCompare(a.split("-")[1]))[0] + "/chrome-linux64/chrome";
const URL = fs.readFileSync("/home/cx/.dsh-02/url.txt","utf8").trim();
const b = await chromium.launch({ executablePath: CHROME, args: ["--no-sandbox","--headless=new"] });
const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
const scripts = [];
p.on("response", r => { if(/ruling-card/.test(r.url())) scripts.push(r.status()+" "+r.url()); });
await p.goto(URL, { waitUntil: "networkidle", timeout: 30000 });
await p.waitForTimeout(2500);
await p.click("text=总裁工作台", { timeout: 8000 }).catch(()=>{});
await p.waitForTimeout(2500);
const info = await p.evaluate(() => {
  const el = document.querySelector('script[src*="ruling-card"]');
  const inline = [...document.querySelectorAll("script:not([src])")].map(s=>s.textContent).filter(t=>t.includes("ruling-card")).map(t=>t.slice(0,200));
  return { parent: el ? el.parentElement.tagName : null, snippet: el ? el.parentElement.innerHTML.slice(0,200) : null, inlineCount: inline.length, inlineSample: inline[0] || null };
});
console.log(JSON.stringify({net: scripts, ...info}, null, 1).slice(0,1200));
await b.close();
