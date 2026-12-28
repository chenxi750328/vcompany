import pkg from '/home/cx/dptest/tools/ui-test/node_modules/playwright-core/index.js';
const {chromium} = pkg;
(async()=>{
  const token=process.argv[2];
  const b=await chromium.launch({executablePath:'/usr/bin/chromium-browser',args:['--no-sandbox','--headless=new']});
  const p=await b.newPage();
  p.on('pageerror',e=>console.log('JSERR',e.message));
  await p.goto('http://127.0.0.1:3081/?token='+token,{waitUntil:'networkidle',timeout:40000});
  await p.waitForTimeout(6000);
  const link=await p.$('text=AGNET 资源列表');
  if(!link){console.log('FAIL: no AGNET link');await b.close();return;}
  await link.click();
  await p.waitForTimeout(6000);
  const h2=await p.evaluate(()=>[...document.querySelectorAll('h2')].map(e=>e.textContent.trim()));
  const hasReviewTable=await p.evaluate(()=>document.body.innerText.includes('评审总表'));
  const agentRows=await p.evaluate(()=>{
    const t=[...document.querySelectorAll('table')].find(t=>t.querySelector('th')&&t.querySelector('th').textContent.trim()==='AGENT');
    return t?t.querySelectorAll('tbody tr').length:0;
  });
  const firstRow=await p.evaluate(()=>{
    const t=[...document.querySelectorAll('table')].find(t=>t.querySelector('th')&&t.querySelector('th').textContent.trim()==='AGENT');
    const r=t&&t.querySelector('tbody tr');
    return r?[...r.cells].map(c=>c.textContent.trim()).join(' | '):'';
  });
  console.log('h2:',h2);
  console.log('评审总表 present:',hasReviewTable);
  console.log('AGNET rows:',agentRows);
  console.log('first row:',firstRow);
  await b.close();
})().catch(e=>console.error('ERR',e.message));
