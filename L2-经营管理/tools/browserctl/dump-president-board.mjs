// 总裁工作台 innerText 全量 dump（只读，仅点侧栏导航，不点任何裁决/签字/驳回按钮）
import { chromium } from "playwright-core";
import fs from "node:fs";
const CHROME = "/home/cx/.cache/ms-playwright/" + fs.readdirSync("/home/cx/.cache/ms-playwright").filter(d=>/^chromium-\d+$/.test(d)).sort((a,b)=>b.split("-")[1].localeCompare(a.split("-")[1]))[0] + "/chrome-linux64/chrome";
const URL = fs.readFileSync("/home/cx/.dsh-02/url.txt","utf8").trim();
const b = await chromium.launch({ executablePath: CHROME, args: ["--no-sandbox","--headless=new"] });
const p = await b.newPage({ viewport: { width: 1440, height: 1200 } });
await p.goto(URL, { waitUntil: "networkidle", timeout: 30000 });
await p.waitForTimeout(1500);
await p.click("text=总裁工作台", { timeout: 8000 }).catch(()=>{});
// 等 API 拉取完成：直到出现「需总裁处理」或超时 15s
for (let i=0;i<30;i++){
  const t = await p.evaluate(()=>document.body.innerText);
  if (t.includes("需总裁处理") && /\【问题\]/.test(t)) break;
  await p.waitForTimeout(500);
}
await p.waitForTimeout(1500);
let t = await p.evaluate(()=>document.body.innerText);
// 只保留总裁工作台面板之后的正文（去掉左侧栏），便于 engine 分卡
const idx = t.indexOf("需总裁处理");
const body = idx>=0 ? t.slice(idx) : t;
fs.writeFileSync("/tmp/president-board.txt", body, "utf8");
await p.screenshot({ path: "/tmp/president-board.png", fullPage:false });
await b.close();
console.log(JSON.stringify({ bytes: body.length, hasCards: /\【问题\]/.test(body),
  cardIds: (body.match(/RUL-[\w-]+|TSK-(?:DEC|DEL|GRV|DEV)-\d+|MTG-[\w-]+/g)||[]).length }, null, 1));
