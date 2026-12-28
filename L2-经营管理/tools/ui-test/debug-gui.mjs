#!/usr/bin/env node
// 调试：点击侧栏评审工作台后，DOM 里到底有什么
import playwright from "playwright-core";
const token = process.argv[2];
const b = await playwright.chromium.launch({ executablePath: "/usr/bin/chromium-browser", args: ["--no-sandbox", "--headless=new"] });
const p = await b.newPage();
await p.goto("http://127.0.0.1:3081/?token=" + token, { waitUntil: "networkidle", timeout: 30000 });
const entry = await p.$('[id="gui-review-panel"]');
console.log("entry found:", !!entry, entry ? await entry.textContent() : "");
if (entry) { await entry.click(); await p.waitForTimeout(3000); }
const text = await p.evaluate(() => document.body.innerText);
console.log("body text length:", text.length);
console.log("contains 汇总与状态:", text.includes("汇总与状态"));
console.log("contains 评审工作台:", text.includes("评审工作台"));
console.log("---- first 700 chars ----");
console.log(text.slice(0, 700));
const ids = await p.evaluate(() => Array.from(document.querySelectorAll("[id]")).map(e => e.id).slice(0, 40));
console.log("ids:", ids.join(", "));
await b.close();
