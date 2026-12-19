import { chromium } from "playwright-core";
import fs from "node:fs";
const CHROME = "/home/cx/.cache/ms-playwright/" + fs.readdirSync("/home/cx/.cache/ms-playwright").filter(d=>/^chromium-\d+$/.test(d)).sort((a,b)=>b.split("-")[1].localeCompare(a.split("-")[1]))[0] + "/chrome-linux64/chrome";
const b = await chromium.launch({ executablePath: CHROME, args: ["--no-sandbox","--headless=new"] });
const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
const reqs = [];
p.on("response", r => { const u=r.url(); if(/api\/meeting|meetings/.test(u)) reqs.push(r.status()+" "+u.replace(/^http:\/\/127.0.0.1:8300/,"")); });
for (const id of ["MTG-20261008-1","MTG-20261115-TEST"]) {
  await p.goto("http://127.0.0.1:8300/meeting.html?id="+id, { waitUntil: "networkidle", timeout: 20000 }).catch(e=>console.log("goto err",e.message));
  await p.waitForTimeout(1200);
  const t = await p.evaluate(()=>document.body.innerText);
  console.log("=== "+id+" ===");
  console.log(t.slice(0,500).replace(/\n/g," | "));
  await p.screenshot({ path: `/tmp/meeting-${id}.png`, fullPage: false });
}
console.log("API calls:", reqs.slice(0,10).join(" ; "));
await b.close();
