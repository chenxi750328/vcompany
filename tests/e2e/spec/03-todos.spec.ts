import { test, expect } from '@playwright/test';

/* ============================================
   L1 · 待办面板 E2E —— TC-GC-02-D1/D2 · TC-GC-07
   TODO(WO-DEV-PRESIDENT-CONSOLE-BOOT-01): bootConsole 时序修复后去掉 fixme
   真源: docs/03-ipd/m0-design/gov-console-测试用例_V3.md
   ============================================ */

const CONSOLE = '/dashboard/president-console.html';

test.describe('L1 · 待办面板（EXEC-02/03）', () => {

  test('TC-GC-02-D1: 3s 内离开加载中且 primary≥1', async ({ page, request }) => {
    const todosResp = await request.get('/api/president/todos');
    expect(todosResp.ok()).toBeTruthy();
    const todosBody = await todosResp.json();
    const primary = todosBody.groups?.primary ?? [];
    expect(primary.length).toBeGreaterThanOrEqual(1);

    await page.goto(CONSOLE, { waitUntil: 'load', timeout: 15000 });

    await page.waitForFunction(
      () => {
        const el = document.getElementById('todos');
        if (!el) return false;
        const text = el.innerText || '';
        return !/加载中/.test(text) && (el.querySelector('.todo') !== null || el.querySelector('.section-title') !== null);
      },
      undefined,
      { timeout: 3000 },
    );

    const blocks = page.locator('#todos .todo');
    await expect(blocks.first()).toBeVisible();
  });

  test('TC-GC-02-D2: gate-badge + 批示/批准可点（不提交 verdict）', async ({ page, request }) => {
    await request.get('/api/president/todos'); // 预热 API

    let approvePosted = false;
    await page.route('**/api/president/todos/**/approve', (route) => {
      approvePosted = true;
      route.abort();
    });
    await page.route('**/api/president/todos/**/reply', (route) => {
      route.abort();
    });

    await page.goto(CONSOLE, { waitUntil: 'load', timeout: 15000 });
    await page.waitForTimeout(3000);

    const firstBlock = page.locator('#todos .todo').first();
    await expect(firstBlock).toBeVisible({ timeout: 5000 });

    await expect(firstBlock.locator('.gate-badge')).toBeVisible();

    const replyBtn = firstBlock.locator('button', { hasText: /^批示$/ });
    if (await replyBtn.count()) {
      await replyBtn.click();
      await expect(firstBlock.locator('.reply-box')).toHaveClass(/open/);
    }

    const approveBtn = firstBlock.locator('button', { hasText: /批准生效|批准|完成/ });
    if (await approveBtn.count()) {
      await approveBtn.click();
    }

    expect(approvePosted).toBe(false);
  });

  test('TC-GC-07: 待办签批列表 API 与 UI 一致', async ({ page, request }) => {
    const todosResp = await request.get('/api/president/todos');
    expect(todosResp.ok()).toBeTruthy();
    const body = await todosResp.json();
    const primary = body.groups?.primary ?? [];
    expect(primary.length).toBeGreaterThanOrEqual(1);
    const firstTitle: string = primary[0].title || '';

    await page.goto(CONSOLE, { waitUntil: 'load', timeout: 15000 });
    await page.waitForTimeout(3000);

    const todosPanel = page.locator('#todos');
    await expect(todosPanel).toContainText('今日主待办');
    if (firstTitle.length >= 4) {
      await expect(todosPanel).toContainText(firstTitle.slice(0, Math.min(12, firstTitle.length)));
    }
    await expect(todosPanel.locator('.gate-badge').first()).toBeVisible();
  });
});
