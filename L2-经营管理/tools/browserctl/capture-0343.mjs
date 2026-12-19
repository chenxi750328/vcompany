// 0343 dual-run 采集：DSH 3081 总裁工作台 vs 8300/todo.html
import { chromium } from "playwright-core";
import fs from "node:fs";

const CHROME = "/home/cx/.cache/ms-playwright/" +
  fs.readdirSync("/home/cx/.cache/ms-playwright")
    .filter(d => /^chromium-\d+$/.test(d))
    .sort((a, b) => b.split("-")[1] - a.split("-")[1])[0] +
  "/chrome-linux64/chrome";

const DSH = "http://127.0.0.1:3081/?token=N2JTnTbAGp_2036hRcYjvNB_NfNAlNjQ2khgVMpOoww";
const SITE = "http://127.0.0.1:8300/todo.html";
const OUT = "/home/cx/dptest/reports/evidence";

const b = await chromium.launch({
  executablePath: CHROME,
  args: ["--no-sandbox", "--headless=new"],
});

// ---------- 1. DSH 3081 ----------
const p1 = await b.newPage({ viewport: { width: 1600, height: 1200 } });
await p1.goto(DSH, { waitUntil: "networkidle", timeout: 45000 });
await p1.waitForTimeout(2500);

let txt = "";
for (let i = 0; i < 4; i++) {
  await p1.click("text=总裁工作台", { timeout: 10000 }).catch(() => {});
  await p1.waitForTimeout(3000);
  txt = await p1.evaluate(() => document.body.innerText || "");
  if (txt.includes("需总裁处理") || txt.includes("【问题】")) break;
}
fs.writeFileSync(`${OUT}/0343-dsh-desk-20261118.txt`, txt);
await p1.screenshot({ path: `${OUT}/0343-dsh-desk-20261118.png`, fullPage: true });
console.log("DSH LEN:", txt.length, "has六段:", txt.includes("【问题】"));

// 首屏（非 fullPage）用于对比图
await p1.screenshot({ path: `${OUT}/0343-cmp-dsh-20261118.png`, fullPage: false });

// ---------- 2. 8300 ----------
const p2 = await b.newPage({ viewport: { width: 1600, height: 1200 } });
await p2.goto(SITE, { waitUntil: "networkidle", timeout: 45000 });
await p2.waitForTimeout(3000);
const txt2 = await p2.evaluate(() => document.body.innerText || "");
fs.writeFileSync(`${OUT}/0343-site8300-todo-20261118.txt`, txt2);
await p2.screenshot({ path: `${OUT}/0343-site8300-todo-20261118.png`, fullPage: true });
await p2.screenshot({ path: `${OUT}/0343-cmp-8300-20261118.png`, fullPage: false });
console.log("8300 LEN:", txt2.length, "has六段:", txt2.includes("【问题】"));

await b.close();
console.log("DONE");
