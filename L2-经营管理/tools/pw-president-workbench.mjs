import pkg from './browserctl/node_modules/playwright-core/index.js';
const { chromium } = pkg;
import fs from 'fs';

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage();
  const url = fs.readFileSync('/home/cx/.dsh-02/url.txt').toString().trim();
  await page.goto(url, { waitUntil: 'networkidle', timeout: 30000 });
  await page.waitForTimeout(3000);

  const btn = await page.locator('button:has-text("总裁工作台")').first();
  if (btn) {
    await btn.click();
    await page.waitForTimeout(3000);
  }

  const text = await page.evaluate(() => document.body.innerText.slice(0, 3000));
  console.log('TEXT:', text);

  const errs = await page.evaluate(() =>
    Array.from(document.querySelectorAll('.error, [class*=error], .red, [style*=red]'))
      .map(e => e.textContent.trim()).filter(Boolean).slice(0, 20)
  );
  console.log('ERRORS:', errs);

  await page.screenshot({ path: 'reports/browserctl/president-workbench.png', fullPage: true });
  await browser.close();
})().catch(e => { console.error('ERR', e.message); process.exit(1); });
