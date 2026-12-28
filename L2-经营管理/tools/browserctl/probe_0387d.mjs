import { chromium } from "playwright-core";
import fs from "node:fs";
const DSH = fs.readFileSync("/home/cx/.dsh-02/url.txt","utf8").trim();
const b = await chromium.launch({ executablePath: "/home/cx/.cache/ms-playwright/chromium-1234/chrome-linux64/chrome", headless: true, args:["--no-sandbox"] });
const p = await (await b.newContext()).newPage();
await p.goto(DSH,{waitUntil:"domcontentloaded"}); await p.waitForTimeout(3000);
const e = await p.evaluate(()=>window.__DSH_BOOT__.entries);
console.log(JSON.stringify(e).slice(0,3000));
await b.close();
