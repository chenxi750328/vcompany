import pkg from '/home/cx/dptest/tools/ui-test/node_modules/playwright-core/index.js';
const {chromium} = pkg;
(async()=>{
  const token=process.argv[2];
  const b=await chromium.launch({executablePath:'/usr/bin/chromium-browser',args:['--no-sandbox','--headless=new']});
  const p=await b.newPage();
  p.on('pageerror',e=>console.log('JSERR',e.message));
  await p.goto('http://127.0.0.1:3081/?token='+token,{waitUntil:'networkidle',timeout:40000});
  await p.waitForTimeout(6000);
  const labels=await p.evaluate(()=>[...document.querySelectorAll('nav a, nav button, aside a, aside button, [role="navigation"] a, [role="navigation"] button')].map(e=>e.textContent.trim()).filter(Boolean));
  console.log('sidebar labels:', labels.length);
  labels.slice(0,40).forEach(l=>console.log('  - '+l));
  await b.close();
})().catch(e=>console.error('ERR',e.message));
