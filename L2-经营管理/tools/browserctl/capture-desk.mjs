import { chromium } from "playwright-core";
import fs from "node:fs";
const CHROME = "/home/cx/.cache/ms-playwright/" + fs.readdirSync("/home/cx/.cache/ms-playwright").filter(d=>/^chromium-\d+$/.test(d)).sort((a,b)=>b.split("-")[1].localeCompare(a.split("-")[1]))[0] + "/chrome-linux64/chrome";
const URL = fs.readFileSync("/home/cx/.dsh-02/url.txt","utf8").trim();
const ts = process.argv[2] || String(Date.now());
const b = await chromium.launch({ executablePath: CHROME, args: ["--no-sandbox","--headless=new"] });
const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
await p.goto(URL, { waitUntil: "networkidle", timeout: 30000 });
await p.waitForTimeout(2000);
for (let i=0;i<3;i++){
  await p.click("text=总裁工作台", { timeout: 10000 }).catch(()=>{});
  await p.waitForTimeout(2000);
  const t = await p.evaluate(() => document.body.innerText || "");
  if (t.includes("需总裁处理")) {
    fs.writeFileSync(`/tmp/deskcheck-${ts}.txt`, t);
    await p.screenshot({ path: `/tmp/deskcheck-${ts}.png`, fullPage: false });
    console.log("OK", t.length, `/tmp/deskcheck-${ts}.txt`, `/tmp/deskcheck-${ts}.png`);
    break;
  }
}
await b.close();
