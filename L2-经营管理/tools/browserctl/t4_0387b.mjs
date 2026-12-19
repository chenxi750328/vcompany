import { chromium } from "playwright-core";
import fs from "node:fs";
const DSH = fs.readFileSync("/home/cx/.dsh-02/url.txt","utf8").trim();
const TOK = fs.readFileSync(process.env.HOME+"/.config/cog/web-token","utf8").trim();
const b = await chromium.launch({ executablePath: "/home/cx/.cache/ms-playwright/chromium-1234/chrome-linux64/chrome", headless: true, args:["--no-sandbox"] });
const p = await (await b.newContext({viewport:{width:1700,height:1400}})).newPage();
const posts=[];
p.on("request", r=>{ if(r.method()==="POST" && r.url().includes("8300")) posts.push({u:r.url().replace("http://127.0.0.1:8300",""), hdr: r.headers()["x-cog-token"]?"HAS_TOKEN":"NO_TOKEN", body:(r.postData()||"").slice(0,100)}); });
p.on("response", async r=>{ if(r.request().method()==="POST" && r.url().includes("8300")) { try{ const t=await r.text(); posts[posts.length-1].status=r.status(); posts[posts.length-1].resp=t.slice(0,100);}catch(e){} } });
await p.goto(DSH,{waitUntil:"domcontentloaded"}); await p.waitForTimeout(2500);
await p.evaluate(t=>localStorage.setItem("cog_token",t), TOK);
await p.reload({waitUntil:"domcontentloaded"}); await p.waitForTimeout(3500);
await p.locator("text=总裁工作台").first().click(); await p.waitForTimeout(3000);
const body = await p.evaluate(()=>document.body.innerText);
console.log("HAS_CARD_TEXT:", body.includes("T4 验证"));
const row = p.locator("tr", { hasText: "T4 验证" }).first();
console.log("row", await row.count());
if(await row.count()){
  const btn = row.locator("button", { hasText: "A：同意" }).first();
  console.log("btnA", await btn.count());
  if(await btn.count()){ await btn.click(); await p.waitForTimeout(2500); }
}
console.log("POSTS:", JSON.stringify(posts, null, 1));
await p.screenshot({path:"/home/cx/dptest/reports/evidence/TSK-DEL-0387/t4_click.png"});
await b.close();
