import { chromium } from "playwright-core";
import fs from "node:fs";
const DSH = fs.readFileSync("/home/cx/.dsh-02/url.txt","utf8").trim();
const TOK = fs.readFileSync(process.env.HOME+"/.config/cog/web-token","utf8").trim();
const b = await chromium.launch({ executablePath: "/home/cx/.cache/ms-playwright/chromium-1234/chrome-linux64/chrome", headless: true, args:["--no-sandbox"] });
const ctx = await b.newContext({ viewport:{width:1600,height:1000} });
const p = await ctx.newPage();
const idreq=[];
p.on("request", r=>{ if(r.url().includes("/api/identity")) idreq.push(r.headers()["x-cog-token"]?"HAS_TOKEN":"NO_TOKEN"); });
async function openPres(){
  await p.locator("text=总裁工作台").first().click(); await p.waitForTimeout(2500);
}
async function state(){
  return await p.evaluate(()=>{
    const btns=[...document.querySelectorAll("button")].map(b=>b.textContent.trim());
    const txt=document.body.innerText;
    return {hasReadOnly: txt.includes("仅总裁可裁决"), ruleBtns: btns.filter(t=>t.includes("裁决")||t.includes("通过")).length, btnCount: btns.length, identityText: (txt.match(/身份 [^·\n]*/)||[""])[0]};
  });
}
await p.goto(DSH,{waitUntil:"domcontentloaded"}); await p.waitForTimeout(3000); await openPres();
const s1 = await state(); console.log("NO_TOKEN:", JSON.stringify(s1), "IDREQ:", JSON.stringify(idreq));
await p.screenshot({path:"/tmp/t2_0387_no_token.png"});
await p.evaluate(t=>localStorage.setItem("cog_token",t), TOK);
idreq.length=0;
await p.reload({waitUntil:"domcontentloaded"}); await p.waitForTimeout(3500); await openPres();
const s2 = await state(); console.log("WITH_TOKEN:", JSON.stringify(s2), "IDREQ:", JSON.stringify(idreq));
await p.screenshot({path:"/tmp/t2_0387_with_token.png"});
// T3 清空 token 再验
await p.evaluate(()=>localStorage.removeItem("cog_token"));
idreq.length=0;
await p.reload({waitUntil:"domcontentloaded"}); await p.waitForTimeout(3500); await openPres();
const s3 = await state(); console.log("CLEARED:", JSON.stringify(s3), "IDREQ:", JSON.stringify(idreq));
await p.screenshot({path:"/tmp/t2_0387_cleared.png"});
await b.close();
