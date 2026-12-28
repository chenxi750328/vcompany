import { chromium } from "playwright-core";
import fs from "node:fs";
const CHROME = "/home/cx/.cache/ms-playwright/" + fs.readdirSync("/home/cx/.cache/ms-playwright").filter(d=>/^chromium-\d+$/.test(d)).sort((a,b)=>b.split("-")[1].localeCompare(a.split("-")[1]))[0] + "/chrome-linux64/chrome";
const URL = fs.readFileSync("/home/cx/.dsh-02/url.txt","utf8").trim();
const b = await chromium.launch({ executablePath: CHROME, args: ["--no-sandbox","--headless=new"] });
const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
await p.goto(URL, { waitUntil: "networkidle", timeout: 30000 });
await p.waitForTimeout(2000);

// 1. 总裁工作台
for (let i=0;i<3;i++) {
  await p.click("text=总裁工作台", { timeout: 10000 }).catch(()=>{});
  await p.waitForTimeout(2500);
  const t = await p.evaluate(() => document.body.innerText || "");
  if (t.includes("需总裁处理")) {
    fs.writeFileSync("/tmp/patrol23-desk.txt", t);
    await p.screenshot({ path: "/tmp/patrol23-desk.png", fullPage: false });
    console.log("DESK OK LEN:", t.length);
    break;
  }
}

// 2-8. sidebar 页面（工作台内切换）
const pages = [
  ["reviews", "评审工作台"],
  ["taskboard", "事务看板"],
  ["status", "状态看板"],
  ["resource", "资源看板"],
  ["requirement", "需求看板"],
  ["knowledge", "知识库"],
  ["rules", "规则"],
];
for (const [name, label] of pages) {
  await p.goto(URL, { waitUntil: "networkidle", timeout: 30000 }).catch(()=>{});
  await p.waitForTimeout(1500);
  await p.click(`text=${label}`, { timeout: 8000 }).catch(()=>{});
  await p.waitForTimeout(3000);
  const t = await p.evaluate(() => document.body.innerText || "");
  fs.writeFileSync(`/tmp/patrol23-${name}.txt`, t);
  console.log(name, "LEN:", t.length);
}

// 9. Meeting 台 = 直开 meeting.html（P18 option b）
await p.goto("http://127.0.0.1:8300/meeting.html", { waitUntil: "networkidle", timeout: 20000 }).catch(()=>{});
await p.waitForTimeout(2000);
const mt = await p.evaluate(() => document.body.innerText || "");
fs.writeFileSync("/tmp/patrol23-meeting.txt", mt);
console.log("meeting LEN:", mt.length);

await b.close();
console.log("PATROL21 DONE");
