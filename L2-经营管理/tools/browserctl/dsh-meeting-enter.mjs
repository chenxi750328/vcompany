import { chromium } from "playwright-core";
import fs from "node:fs";
const CHROME = "/home/cx/.cache/ms-playwright/" + fs.readdirSync("/home/cx/.cache/ms-playwright").filter(d=>/^chromium-\d+$/.test(d)).sort((a,b)=>b.split("-")[1].localeCompare(a.split("-")[1]))[0] + "/chrome-linux64/chrome";
const URL = fs.readFileSync("/home/cx/.dsh-02/url.txt","utf8").trim();
const b = await chromium.launch({ executablePath: CHROME, args: ["--no-sandbox","--headless=new"] });
const ctx = b.contexts()[0] || await b.newContext();
const p = await ctx.newPage();
await p.goto(URL, { waitUntil: "networkidle", timeout: 30000 });
await p.waitForTimeout(2000);
await p.click("text=Meeting 台", { timeout: 8000 }).catch(()=>{});
await p.waitForTimeout(2000);
// 抓「进入会议」第一个按钮并点
const btns = await p.$$("text=进入会议");
console.log("进入会议 按钮数:", btns.length);
if (btns.length) {
  const pagesBefore = ctx.pages().length;
  await btns[0].click({ timeout: 5000 }).catch(e=>console.log("click err:", e.message.slice(0,60)));
  await p.waitForTimeout(3000);
  const pagesAfter = ctx.pages().length;
  console.log("点击后页面数:", pagesBefore, "->", pagesAfter);
  for (const pg of ctx.pages()) console.log("  页:", pg.url());
  if (pagesAfter > pagesBefore) {
    const np = ctx.pages()[ctx.pages().length-1];
    await np.waitForTimeout(1500);
    const t = await np.evaluate(()=>document.body.innerText);
    fs.writeFileSync("/tmp/dsh-meeting-entered.txt", t);
    console.log("新页文本前 300:", t.slice(0,300).replace(/\n/g," | "));
    await np.screenshot({ path: "/tmp/dsh-meeting-entered.png" });
  }
}
await b.close();
