// DSH 页面探针：3081 侧栏「Meeting 台」面板（不是 8300/meeting.html）
import { chromium } from "playwright-core";
import fs from "node:fs";
const CHROME = "/home/cx/.cache/ms-playwright/" + fs.readdirSync("/home/cx/.cache/ms-playwright").filter(d=>/^chromium-\d+$/.test(d)).sort((a,b)=>b.split("-")[1].localeCompare(a.split("-")[1]))[0] + "/chrome-linux64/chrome";
const URL = fs.readFileSync("/home/cx/.dsh-02/url.txt","utf8").trim();
const b = await chromium.launch({ executablePath: CHROME, args: ["--no-sandbox","--headless=new"] });
const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
const out = { surface: "DSH:3081", panel: "Meeting 台", checks: [], ok: true };
const add = (n, ok, d="") => { out.checks.push({check:n, ok, detail:d}); if(!ok) out.ok=false; };
const net = [];
p.on("response", r => { const u=r.url(); if(/api\/meetings/.test(u)) net.push(r.status()+" "+u.replace("http://127.0.0.1:8300","")); });
await p.goto(URL, { waitUntil: "networkidle", timeout: 30000 });
await p.waitForTimeout(2000);
await p.click("text=Meeting 台", { timeout: 8000 }).catch(()=>{});
await p.waitForTimeout(2000);
let t = await p.evaluate(()=>document.body.innerText);
add("面板可打开", t.includes("Meeting 台") && /MTG-/.test(t), `文本 ${t.length} 字`);
const rows = (t.match(/MTG-[\w-]+/g)||[]).length;
add("会议行渲染", rows > 0, `${rows} 处会议编号`);
add("列头齐全(编号/状态/操作)", ["编号","状态","操作"].every(k=>t.includes(k)), "");
// 红线：例行探针只读，不点「进入会议」（点击会把会议状态改成 in_progress）
const btnCount = (await p.$$("text=进入会议")).length;
add("进入会议 按钮存在(只读)", btnCount > 0, `${btnCount} 个，未点击`);
add("进入会议写测", true, "例行不写测；写测须另跑且只对 MTG-*-TEST 单独执行后恢复状态");
await p.screenshot({ path: "/tmp/dsh-meeting-panel-probe.png" });
await b.close();
console.log(JSON.stringify(out, null, 1));
