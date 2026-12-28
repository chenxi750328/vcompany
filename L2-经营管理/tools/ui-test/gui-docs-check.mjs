import pkg from '/home/cx/dptest/tools/ui-test/node_modules/playwright-core/index.js';
const {chromium} = pkg;
(async()=>{
  const token=process.argv[2];
  const b=await chromium.launch({executablePath:'/usr/bin/chromium-browser',args:['--no-sandbox','--headless=new']});
  const p=await b.newPage();
  p.on('pageerror',e=>console.log('JSERR',e.message));
  await p.goto('http://127.0.0.1:3081/?token='+token,{waitUntil:'networkidle',timeout:40000});
  await p.waitForTimeout(6000);
  const link=await p.$('text=评审工作台');
  if(!link){console.log('FAIL: no 评审工作台 link');await b.close();return;}
  await link.click();
  await p.waitForTimeout(6000);
  const rows=await p.evaluate(()=>[...document.querySelectorAll('#docs tbody tr')].map(r=>[...r.cells].map(c=>c.textContent.trim())));
  console.log('doc rows',rows.length);
  rows.forEach(r=>console.log('  '+r.join(' | ')));
  const bad=rows.filter(r=>r[0].includes('%E'));
  console.log('mojibake rows:',bad.length);
  await b.close();
})().catch(e=>console.error('ERR',e.message));
