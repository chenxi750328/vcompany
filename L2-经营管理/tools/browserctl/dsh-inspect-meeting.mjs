import { chromium } from "playwright-core";
import fs from "node:fs";
const CHROME = "/home/cx/.cache/ms-playwright/" + fs.readdirSync("/home/cx/.cache/ms-playwright").filter(d=>/^chromium-\d+$/.test(d)).sort((a,b)=>b.split("-")[1].localeCompare(a.split("-")[1]))[0] + "/chrome-linux64/chrome";
const URL = fs.readFileSync("/home/cx/.dsh-02/url.txt","utf8").trim();
const b = await chromium.launch({ executablePath: CHROME, args: ["--no-sandbox","--headless=new"] });
const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
await p.goto(URL, { waitUntil: "networkidle", timeout: 30000 });
await p.waitForTimeout(2000);
await p.click("text=Meeting 台", { timeout: 8000 }).catch(()=>{});
await p.waitForTimeout(2000);
const info = await p.evaluate(() => {
  const out = {};
  const all = [...document.querySelectorAll("*")].filter(e => e.children.length === 0 && (e.textContent||"").trim() === "进入会议");
  out.enterButtons = all.slice(0,2).map(e => ({ tag: e.tagName, cls: e.className, html: e.outerHTML.slice(0,200), hasOnclick: !!e.onclick }));
  const nav = [...document.querySelectorAll("*")].filter(e => e.children.length === 0 && (e.textContent||"").trim() === "Meeting 台");
  out.sidebar = nav.slice(0,2).map(e => ({ tag: e.tagName, cls: e.className, html: e.outerHTML.slice(0,200) }));
  // 找 iframe
  out.iframes = [...document.querySelectorAll("iframe")].map(f => f.src);
  return out;
});
console.log(JSON.stringify(info, null, 1).slice(0, 1500));
await b.close();
