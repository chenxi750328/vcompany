import { chromium } from "playwright-core";
import fs from "node:fs";
const CHROME = "/home/cx/.cache/ms-playwright/" + fs.readdirSync("/home/cx/.cache/ms-playwright").filter(d=>/^chromium-\d+$/.test(d)).sort((a,b)=>b.split("-")[1].localeCompare(a.split("-")[1]))[0] + "/chrome-linux64/chrome";
const URL0 = fs.readFileSync("/home/cx/.dsh-02/url.txt","utf8").trim();
const base = "http://127.0.0.1:8300";
const b = await chromium.launch({ executablePath: CHROME, args: ["--no-sandbox","--headless=new"] });
const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
const t0 = Date.now();
await p.goto(base + "/meeting.html", { waitUntil: "networkidle", timeout: 30000 }).catch(e=>console.log("goto err", e.message));
await p.waitForTimeout(1500);
console.log("LIST TEXT:", (await p.evaluate(()=>document.body.innerText)).slice(0,600).replace(/\n/g," | "));
// 点第一个「进入 →」
const links = await p.$$("text=进入");
console.log("进入 buttons:", links.length);
if (links.length) {
  await links[0].click().catch(e=>console.log("click err", e.message));
  await p.waitForTimeout(2500);
  const t = await p.evaluate(()=>document.body.innerText);
  fs.writeFileSync("/tmp/meeting-room.txt", t);
  await p.screenshot({ path: "/tmp/meeting-room.png", fullPage: false });
  console.log("ROOM TEXT:", t.slice(0,900).replace(/\n/g," | "));
  console.log("has 输入/发言:", /发言|发送|输入/.test(t));
  console.log("has transcript:", /transcript|纪要|消息/.test(t));
}
await b.close();
console.log("elapsed_ms:", Date.now()-t0);
