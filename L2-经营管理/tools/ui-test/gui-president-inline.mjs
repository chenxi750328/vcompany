/**
 * gui-president-inline.mjs —— 复算「总裁工作台」内联处置控件
 *
 * 验证点：
 *   1) 侧栏「总裁工作台」可打开，分两表（#todos 需总裁处理 / #todos-other 不需）。
 *   2) #todos 每行都有内联处置控件（button/select/textarea），且旧的「处理 ↗」跳页链接已消失。
 *   3) 需总裁处理表含 签裁决 / 答复并闭环 / 确认时间并呼叫 三类控件。
 *   4) #todos-other 含「复跑门禁」按钮，点击后返回 rc（就地显示，不跳页）。
 *   5) 全程无 JS 报错（pageerror + console.error）。
 *
 * 用法：node tools/ui-test/gui-president-inline.mjs [token]
 */
import pkg from '/home/cx/dptest/tools/ui-test/node_modules/playwright-core/index.js';
const { chromium } = pkg;

const TOKEN = process.argv[2] || 'ieYnAKNWUqxcGo7lOc2C7a4hknVm97Fp0WHvdslCAqQ';
const URL = 'http://127.0.0.1:3081/?token=' + TOKEN;

const pass = [], fail = [];
function chk(name, ok, detail) { (ok ? pass : fail).push(name + '  [' + detail + ']'); }
function print() {
  console.log(pass.map((x) => '✅ ' + x).join('\n'));
  console.log(fail.map((x) => '❌ ' + x).join('\n'));
  console.log('total=' + (pass.length + fail.length) + ' pass=' + pass.length + ' fail=' + fail.length);
  process.exit(fail.length ? 1 : 0);
}

(async () => {
  const browser = await chromium.launch({ executablePath: '/usr/bin/chromium-browser', args: ['--no-sandbox', '--headless=new'] });
  const page = await browser.newPage();
  const jserr = [];
  page.on('pageerror', (e) => jserr.push('pageerror: ' + e.message));
  page.on('console', (m) => { if (m.type() === 'error') jserr.push('console: ' + m.text()); });

  await page.goto(URL, { waitUntil: 'domcontentloaded', timeout: 45000 });

  // 等侧栏出现（SPA 挂载）
  let presBtn = null;
  for (let i = 0; i < 24; i++) {
    presBtn = (await page.$('button[aria-label="总裁工作台"]')) || (await page.$('text=总裁工作台'));
    if (presBtn) break;
    await page.waitForTimeout(500);
  }
  chk('侧栏存在「总裁工作台」', !!presBtn, presBtn ? 'found' : 'missing');
  if (!presBtn) { await browser.close(); print(); return; }

  await presBtn.click();
  await page.waitForSelector('#todos', { timeout: 20000 }).catch(() => {});
  await page.waitForTimeout(2500);

  // 1) 两表结构
  const two = await page.evaluate(() =>
    [document.getElementById('todos'), document.getElementById('todos-other')].filter(Boolean).length);
  chk('两表结构（需处理/不需处理）', two === 2, two + ' 表');

  // 2) 需总裁处理表：每行都有内联控件
  const presRows = await page.evaluate(() => document.querySelectorAll('#todos tbody tr').length);
  chk('需总裁处理表有行', presRows > 0, presRows + ' 行');

  const presCtl = await page.evaluate(() => {
    const rows = [...document.querySelectorAll('#todos tbody tr')];
    let withCtl = 0;
    const labels = new Set();
    for (const r of rows) {
      const ctl = r.querySelectorAll('button, select, textarea');
      if (ctl.length > 0) withCtl++;
      r.querySelectorAll('button').forEach((b) => labels.add(b.textContent.trim()));
    }
    const oldLink = [...document.querySelectorAll('#todos a')].filter((a) => a.textContent.indexOf('处理') >= 0).length;
    return { total: rows.length, withCtl, labels: [...labels], oldLink };
  });
  chk('需总裁处理每行都有内联控件',
    presCtl.total > 0 && presCtl.withCtl === presCtl.total,
    presCtl.withCtl + '/' + presCtl.total + ' 行 · 按钮: ' + presCtl.labels.join('|'));
  chk('旧「处理 ↗」跳页链接已移除', presCtl.oldLink === 0, presCtl.oldLink + ' 个残留');
  chk('含 签裁决/答复并闭环/确认时间并呼叫 控件',
    presCtl.labels.includes('签裁决') && presCtl.labels.includes('答复并闭环') && presCtl.labels.includes('确认时间并呼叫'),
    presCtl.labels.join('|'));

  // 3) 不需总裁处理表 + 复跑门禁
  const otherRows = await page.evaluate(() => document.querySelectorAll('#todos-other tbody tr').length);
  chk('不需总裁处理表有行', otherRows > 0, otherRows + ' 行');
  const rerunCount = await page.evaluate(() =>
    [...document.querySelectorAll('#todos-other button')].filter((b) => b.textContent.trim() === '复跑门禁').length);
  chk('其他表含「复跑门禁」按钮', rerunCount > 0, rerunCount + ' 个');

  // 4) 点击「复跑门禁」→ 返回 rc
  let rerunOk = false, rerunDetail = 'not clicked';
  if (rerunCount > 0) {
    await page.evaluate(() => {
      const b = [...document.querySelectorAll('#todos-other button')].find((x) => x.textContent.trim() === '复跑门禁');
      if (b) b.click();
    });
    for (let i = 0; i < 40; i++) {
      const out = await page.evaluate(() => {
        const pre = [...document.querySelectorAll('#todos-other pre')].map((p) => p.textContent).join('\n');
        const btn = [...document.querySelectorAll('#todos-other button')].map((b) => b.textContent.trim()).join('|');
        return pre + '\n' + btn;
      });
      const m = out.match(/rc=\d+/);
      if (m) { rerunOk = true; rerunDetail = m[0] + ' · ' + (out.match(/FAIL|PASS/)?.[0] || ''); break; }
      await page.waitForTimeout(500);
    }
  }
  chk('点击「复跑门禁」返回 rc', rerunOk, rerunDetail);

  // 5) 无 JS 错误
  chk('无 JS 错误', jserr.length === 0, jserr.slice(0, 3).join(' | '));

  await browser.close();
  print();
})().catch((e) => { console.error('ERR', e.message); process.exit(2); });
