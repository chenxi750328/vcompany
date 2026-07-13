import { test, expect } from '@playwright/test';

/* ============================================
   JS 语法检查 —— 遍历所有 dashboard 页面,
   确保浏览器控制台零 SyntaxError。
   这就抓得到 const dispatchProgressEl 那类 bug。
   ============================================ */

const DASHBOARD_PAGES = [
  '/dashboard/president-console.html',
  '/dashboard/president-burndown.html',
  '/dashboard/qa-routines.html',
  '/dashboard/reviews.html',
  '/dashboard/md-viewer.html',
  '/dashboard/tr1-materials.html',
  '/dashboard/issues.html',
  '/dashboard/team-admin.html',
  '/dashboard/work-orders-overview.html',
];

test.describe('L0 · 全页 JS 语法 / 控制台零红', () => {

  for (const pagePath of DASHBOARD_PAGES) {
    test(`零 JS 运行时错: ${pagePath}`, async ({ page }) => {
      const runtimeErrors: string[] = [];
      const missingResources: string[] = [];

      page.on('pageerror', (err) => runtimeErrors.push(err.message));
      page.on('console', (msg) => {
        if (msg.type() === 'error') {
          // 区分 404 资源缺失(另一类问题)和真 JS 错
          if (msg.text().includes('404') || msg.text().includes('Failed to load resource'))
            missingResources.push(msg.text());
          else
            runtimeErrors.push(msg.text());
        }
      });

      await page.goto(pagePath, { waitUntil: 'load', timeout: 15000 });
      await page.waitForTimeout(2000);

      // 必须:零 JS 语法/运行时错误(这里抓到 SyntaxError/TypeError)
      expect(runtimeErrors).toEqual([]);
      // 可选:资源缺失情况可记录但不 BLOCK(当前阶段允许 404 已知问题)
      if (missingResources.length > 0) {
        test.info().annotations.push({
          type: 'warn',
          description: `缺失资源: ${missingResources.join(', ')}`,
        });
      }
    });
  }
});


test.describe('L0 · API health 探针', () => {

  test('/api/health 返回 ok', async ({ request }) => {
    const resp = await request.get('/api/health');
    expect(resp.ok()).toBeTruthy();
    const body = await resp.json();
    expect(body.ok).toBe(true);
    // 确保有版本信息(当前或占位)
    expect(body).toHaveProperty('service');
  });

  test('/api/president/agents 返回 AG 列表', async ({ request }) => {
    const resp = await request.get('/api/president/agents');
    expect(resp.ok()).toBeTruthy();
    const body = await resp.json();
    expect(body.agents.length).toBeGreaterThanOrEqual(1);
    // 至少应包含 VP 和若干执行 AG
    const ids = body.agents.map(a => a.memberId);
    expect(ids).toContain('human-vp');
  });

  test('/api/president/todos 可达', async ({ request }) => {
    const resp = await request.get('/api/president/todos');
    expect(resp.ok()).toBeTruthy();
  });

  test('/api/president/orders 可达', async ({ request }) => {
    const resp = await request.get('/api/president/orders');
    expect(resp.ok()).toBeTruthy();
  });
});
