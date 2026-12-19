import { chromium } from "playwright-core";
import fs from "node:fs";
const CHROME = "/home/cx/.cache/ms-playwright/" + fs.readdirSync("/home/cx/.cache/ms-playwright").filter(d=>/^chromium-\d+$/.test(d)).sort((a,b)=>b.split("-")[1].localeCompare(a.split("-")[1]))[0] + "/chrome-linux64/chrome";
const URL = fs.readFileSync("/home/cx/.dsh-02/url.txt","utf8").trim();
const b = await chromium.launch({ executablePath: CHROME, args: ["--no-sandbox","--headless=new"] });
const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
await p.goto(URL, { waitUntil: "networkidle", timeout: 30000 });
await p.waitForTimeout(2000);
const pages = [
  ["reviews", "评审工作台"],
  ["taskboard", "事务看板"],
  ["status", "状态看板"],
  ["resource", "资源看板"],
  ["requirement", "需求看板"],
  ["knowledge", "知识库"],
  ["rules", "规则"],
];
const out = {};
for (const [name, label] of pages) {
  await p.goto(URL, { waitUntil: "networkidle", timeout: 30000 }).catch(()=>{});
  await p.waitForTimeout(1500);
  await p.click(`text=${label}`, { timeout: 8000 }).catch(()=>{});
  await p.waitForTimeout(3000);
  const t = await p.evaluate(() => document.body.innerText || "");
  fs.writeFileSync(`/tmp/patrol2000-${name}.txt`, t);
  await p.screenshot({ path: `/tmp/patrol2000-${name}.png`, fullPage: false });
  out[name] = { label, len: t.length, file: `/tmp/patrol2000-${name}.txt` };
  console.log(name, "LEN:", t.length);
}
console.log(JSON.stringify(out));
await b.close();
