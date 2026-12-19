import { chromium } from "playwright-core";
import fs from "node:fs";
const CHROME = "/home/cx/.cache/ms-playwright/" + fs.readdirSync("/home/cx/.cache/ms-playwright").filter(d=>/^chromium-\d+$/.test(d)).sort((a,b)=>b.split("-")[1].localeCompare(a.split("-")[1]))[0] + "/chrome-linux64/chrome";
const b = await chromium.launch({ executablePath: CHROME, args: ["--no-sandbox","--headless=new"] });
const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
await p.goto("http://127.0.0.1:8300/meeting.html", { waitUntil: "networkidle" });
await p.waitForTimeout(1500);
const hrefs = await p.$$eval('a[href*="/meeting.html?id="]', as=>as.map(a=>a.getAttribute("href")));
console.log("进入链接数量:", hrefs.length, "| 示例:", hrefs.slice(0,3).join(", "));
if (hrefs.length) {
  await p.click('a[href*="/meeting.html?id="]');
  await p.waitForTimeout(1500);
  console.log("点击后 URL:", p.url());
  const t = await p.evaluate(()=>document.body.innerText);
  console.log("房间页特征(有实时发言记录?):", t.includes("实时发言记录"));
}
await b.close();
