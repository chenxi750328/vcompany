import { test, expect } from '@playwright/test';

/* ============================================
   L2 · 回归测试 —— 已发现的故障不再复发
   ============================================ */

const BASE = 'http://127.0.0.1:18766';

test.describe('L2 · 已修故障回归', () => {

  test('R1-const重复声明:president-console 不报 SyntaxError', async ({ page }) => {
    /* 2026-07-13 总裁发现的 dispatchProgressEl 重复声明 */
    const pageErrors: string[] = [];
    page.on('pageerror', (err) => pageErrors.push(err.message));

    await page.goto(`${BASE}/dashboard/president-console.html`, { waitUntil: 'load', timeout: 15000 });
    await page.waitForTimeout(2000);

    const syntaxErrors = pageErrors.filter(e => /SyntaxError/i.test(e) || /already.*declared/i.test(e));
    expect(syntaxErrors).toEqual([]);
    // 同时保证无可疑 JS 错误(403/404 网络请求不算)
  });

  test('R2-根路径不该吐目录列表', async ({ page }) => {
    /* 2026-07-13 根路径 http://127.0.0.1:18766/ 显示的是目录列表 */
    const resp = await page.goto(BASE, { timeout: 10000 });
    expect(resp?.status()).toBe(200);
    const body = await resp?.text() || '';
    // 不应包含"Directory listing"(SimpleHTTPRequestHandler 默认行为)
    expect(body).not.toContain('Directory listing');
    // 应该跳转到 /dashboard/ 或返回有意义的页面
    expect(body).not.toContain('.env.delegated.local');
  });

  test('R3-18766 仅 IPv4:IPv6 应返回失败', async ({ request }) => {
    /* B-12 发现:service 只 listen 127.0.0.1 不 listen [::1] */
    const resp = await request.get('http://[::1]:18766/api/health').catch(e => e);
    // 预期连接被拒（=服务只绑 IPv4,当前接受此项作为约束）
    const ok = resp.ok !== undefined ? resp.ok : false;
    expect(ok).toBeFalsy();
  });

  test('R4-根路径 /president-console.html 应 301 跳转到 /dashboard/', async ({ request }) => {
    const resp = await request.get('/president-console.html', { maxRedirects: 0 });
    expect(resp.status()).toBe(301);
    const location = resp.headers()['location'] || '';
    expect(location).toContain('/dashboard/');
  });
});
