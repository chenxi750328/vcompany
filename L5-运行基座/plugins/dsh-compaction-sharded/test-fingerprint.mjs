/** 输入指纹自测：node test-fingerprint.mjs */
import { fingerprintInput, defaultEstTokens } from "./plan.mjs";
let P=0,F=0;
const ok=(n,c,e="")=>c?(P++,console.log("  ✓ "+n)):(F++,console.log("  ✗ "+n+" "+e));

const M=[{role:"user",content:[{type:"text",text:"abc"}]},
         {role:"assistant",content:[{type:"text",text:"defg"}]}];

console.log("A. 三个字段都在且自洽");
const f=fingerprintInput(M);
ok("count=2", f.count===2, String(f.count));
ok("estTokens = 两条之和", f.estTokens===M.reduce((a,m)=>a+defaultEstTokens(m),0), String(f.estTokens));
ok("hash 是 16 位 hex", /^[0-9a-f]{16}$/.test(f.hash), f.hash);
ok("roles 分布", f.roles.user===1 && f.roles.assistant===1, JSON.stringify(f.roles));

console.log("B. **可复核性**：同输入同 hash，改一个字就变（这是它唯一的用处）");
ok("同输入同 hash", fingerprintInput(M).hash===f.hash);
const M2=JSON.parse(JSON.stringify(M)); M2[0].content[0].text="abd";
ok("改一个字 hash 变", fingerprintInput(M2).hash!==f.hash);
ok("改一个字 count 不变", fingerprintInput(M2).count===f.count);
const M3=JSON.parse(JSON.stringify(M)); M3.push({role:"tool",content:[{type:"text",text:"x"}]});
ok("多一条 hash 变", fingerprintInput(M3).hash!==f.hash);

console.log("C. 边界");
ok("空数组不抛", (()=>{const r=fingerprintInput([]);return r.count===0&&r.estTokens===0&&/^[0-9a-f]{16}$/.test(r.hash);})());
ok("undefined 不抛", fingerprintInput(undefined).count===0);
ok("未知 role 记 unknown", fingerprintInput([{content:[]}]).roles.unknown===1);

console.log(`\n结果：${P} 通过 / ${F} 失败`);
process.exit(F===0?0:1);
