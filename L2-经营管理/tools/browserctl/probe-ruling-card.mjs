import { chromium } from "playwright-core";
import fs from "node:fs";
const CHROME = "/home/cx/.cache/ms-playwright/" + fs.readdirSync("/home/cx/.cache/ms-playwright").filter(d=>/^chromium-\d+$/.test(d)).sort((a,b)=>b.split("-")[1].localeCompare(a.split("-")[1]))[0] + "/chrome-linux64/chrome";
const URL = fs.readFileSync("/home/cx/.dsh-02/url.txt","utf8").trim();
const b = await chromium.launch({ executablePath: CHROME, args: ["--no-sandbox","--headless=new"] });
const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
await p.goto(URL, { waitUntil: "networkidle", timeout: 30000 });
await p.waitForTimeout(2500);
await p.click("text=总裁工作台", { timeout: 8000 }).catch(()=>{});
await p.waitForTimeout(3000);
const r = await p.evaluate(() => ({
  rulingCards: document.querySelectorAll("ruling-card").length,
  defined: !!customElements.get("ruling-card"),
  scripts: [...document.querySelectorAll("script[src]")].map(s=>s.src).filter(s=>/ruling|shared|8300/.test(s)),
  bgSample: (document.body.innerText.match(/【背景】[\s\S]{0,60}/) || [null])[0],
  has问题: document.body.innerText.includes("【问题】"),
}));
console.log(JSON.stringify(r, null, 1));
await b.close();
