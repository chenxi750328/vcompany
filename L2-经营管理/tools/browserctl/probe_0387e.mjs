import { chromium } from "playwright-core";
import fs from "node:fs";
const DSH = fs.readFileSync("/home/cx/.dsh-02/url.txt","utf8").trim();
const b = await chromium.launch({ executablePath: "/home/cx/.cache/ms-playwright/chromium-1234/chrome-linux64/chrome", headless: true, args:["--no-sandbox"] });
const p = await (await b.newContext()).newPage();
await p.goto(DSH,{waitUntil:"domcontentloaded"}); await p.waitForTimeout(2000);
const e = await p.evaluate(()=>window.__DSH_BOOT__.entries.filter(x=>/vcompany/.test(x.id)));
console.log(JSON.stringify(e));
await b.close();
