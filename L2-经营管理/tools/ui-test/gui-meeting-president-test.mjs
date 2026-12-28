import pkg from '/home/cx/dptest/tools/ui-test/node_modules/playwright-core/index.js';
const {chromium} = pkg;
const pass=[], fail=[];
function chk(name, ok, detail){ (ok?pass:fail).push(name+'  ['+detail+']'); }
(async()=>{
  const token=process.argv[2];
  const b=await chromium.launch({executablePath:'/usr/bin/chromium-browser',args:['--no-sandbox','--headless=new']});
  const p=await b.newPage();
  const jserr=[];
  p.on('pageerror',e=>jserr.push(e.message));
  await p.goto('http://127.0.0.1:3081/?token='+token,{waitUntil:'networkidle',timeout:40000});
  await p.waitForTimeout(6000);

  // Meeting 台
  const mt=await p.$('text=Meeting 台');
  chk('侧栏存在「Meeting 台」', !!mt, mt?'found':'missing');
  if(mt){ await mt.click(); await p.waitForTimeout(5000); }
  const inputs=await p.evaluate(()=>[...document.querySelectorAll('input')].map(i=>i.placeholder));
  chk('会议表单含 时间/发起人/与会人/议题', inputs.some(x=>x.includes('时间'))&&inputs.some(x=>x.includes('发起'))&&inputs.some(x=>x.includes('与会'))&&inputs.some(x=>x.includes('议题')), inputs.join(','));
  const enterBtn=await p.evaluate(()=>[...document.querySelectorAll('button')].filter(x=>x.textContent.trim()==='进入会议').length);
  chk('有「进入会议」按钮', enterBtn>0, enterBtn+' 个');
  const mrows=await p.evaluate(()=>document.querySelectorAll('#meetings tbody tr').length);
  chk('会议表有行', mrows>0, mrows+' 行');
  const cols=await p.evaluate(()=>[...document.querySelectorAll('#meetings th')].map(t=>t.textContent.trim()));
  chk('会议表列含 时间/时长/发起人/与会人', cols.includes('时间')&&cols.includes('时长')&&cols.includes('发起人')&&cols.includes('与会人'), cols.join(','));

  // 总裁工作台
  const pt=await p.$('text=总裁工作台');
  if(pt){ await pt.click(); await p.waitForTimeout(5000); }
  const two=await p.evaluate(()=>[document.getElementById('todos'), document.getElementById('todos-other')].filter(Boolean).length);
  chk('总裁工作台分两表(需处理/不需处理)', two===2, two+' 表');
  const presRows=await p.evaluate(()=>document.querySelectorAll('#todos tbody tr').length);
  const otherRows=await p.evaluate(()=>document.querySelectorAll('#todos-other tbody tr').length);
  chk('需总裁处理有行', presRows>0, presRows+' 行');
  chk('不需总裁处理有行', otherRows>0, otherRows+' 行');

  // AGNET 分组
  const ag=await p.$('text=AGNET 资源列表');
  if(ag){ await ag.click(); await p.waitForTimeout(6000); }
  const groups=await p.evaluate(()=>[...document.querySelectorAll('button')].filter(x=>x.textContent.trim()==='展开').length);
  chk('AGNET 按后端分组且默认折叠', groups>0, groups+' 个「展开」按钮');
  const agnetRows=await p.evaluate(()=>{
    const ts=[...document.querySelectorAll('table')].filter(t=>t.querySelector('th')&&t.querySelector('th').textContent.trim()==='AGENT');
    return {tables:ts.length, rows:ts.reduce((s,t)=>s+t.querySelectorAll('tbody tr').length,0)};
  });
  chk('AGNET 逐条默认折叠(不渲染 103 行)', agnetRows.rows===0, agnetRows.tables+' 个分组表, 逐条 '+agnetRows.rows+' 行');

  chk('无 JS 错误', jserr.length===0, jserr.join(';'));
  console.log(pass.map(x=>'✅ '+x).join('\n'));
  console.log(fail.map(x=>'❌ '+x).join('\n'));
  console.log('total='+(pass.length+fail.length)+' pass='+pass.length+' fail='+fail.length);
  await b.close();
})().catch(e=>console.error('ERR',e.message));
