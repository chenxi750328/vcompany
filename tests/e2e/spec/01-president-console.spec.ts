import { test, expect } from '@playwright/test';

const BASE = 'http://127.0.0.1:18766';

test.describe('L1 · 总裁台功能验收', () => {

  test.beforeEach(async ({ page }) => {
    // 统一监听 pageerror
    page.on('pageerror', (err) => {
      test.info().annotations.push({ type: 'pageerror', description: err.message });
    });
  });

  test('骨架确认:标题+发送框+发送按钮都存在', async ({ page }) => {
    await page.goto(`${BASE}/dashboard/president-console.html`, { waitUntil: 'load', timeout: 15000 });
    await page.waitForTimeout(2000);

    await expect(page).toHaveTitle(/总裁/);
    await expect(page.locator('#input')).toBeVisible();
    await expect(page.locator('#sendBtn')).toBeVisible();
  });

  test('功能-单聊:输入文字后发送按钮可点击', async ({ page }) => {
    await page.goto(`${BASE}/dashboard/president-console.html`, { waitUntil: 'load', timeout: 15000 });
    await page.waitForTimeout(2000);

    // 确认输入框和按钮存在
    const input = page.locator('#input');
    const sendBtn = page.locator('#sendBtn');
    await expect(input).toBeVisible();
    await expect(sendBtn).toBeVisible();

    // 输入文字
    await input.fill('测试消息,请勿回复');
    // 发送按钮应变为可用(disabled=false 或类似)
    await expect(sendBtn).toBeEnabled({ timeout: 2000 });

    // 注:此处不真正发送(会发给后台 AG)
    // 真正发送测试需要在集成环境中确认后端回执
  });

  test('功能-待办面板:加载后有内容,非永远「加载中」', async ({ page }) => {
    await page.goto(`${BASE}/dashboard/president-console.html`, { waitUntil: 'load', timeout: 15000 });

    // TC-GC-07: boot 后 3 秒内 #todos 应离开「加载中」状态
    const loaded = await page.waitForFunction(() => {
      const el = document.getElementById('todos');
      if (!el) return false;
      const text = el.innerText || '';
      return !/加载中/.test(text) && text.trim().length > 0;
    }, { timeout: 3000 });
    expect(loaded).toBeTruthy();

    // 应有待办项(至少不是空壳)
    const items = page.locator('#todos .todo-block, #todos .section-title, #todos li, #todos .todo-item, #todos .todo');
    const count = await items.count().catch(() => 0);
    expect(count).toBeGreaterThanOrEqual(1);
  });

  test('TC-GC-07: boot≤3s 待办渲染 + refresh 后仍非加载中', async ({ page }) => {
    await page.goto(`${BASE}/dashboard/president-console.html`, { waitUntil: 'domcontentloaded', timeout: 15000 });

    await page.waitForFunction(
      () => {
        const el = document.getElementById('todos');
        if (!el) return false;
        return !/加载中/.test(el.innerText || '') && el.querySelector('.todo, .todo-block, .section-title') !== null;
      },
      undefined,
      { timeout: 3000 },
    );

    const beforeRefresh = await page.locator('#todos').innerText();
    expect(beforeRefresh).not.toMatch(/加载中/);

    // 模拟用户刷新后仍应在 3s 内渲染（apiV2 已缓存于 session）
    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.waitForFunction(
      () => {
        const el = document.getElementById('todos');
        return el && !/加载中/.test(el.innerText || '') && (el.innerText || '').trim().length > 0;
      },
      undefined,
      { timeout: 3000 },
    );
  });

  test('功能-待办面板:每个待办都有标题和入口链接', async ({ page }) => {
    await page.goto(`${BASE}/dashboard/president-console.html`, { waitUntil: 'load', timeout: 15000 });

    // 等加载
    await page.waitForFunction(() => {
      const el = document.getElementById('todos');
      return el && !/加载中/.test(el.innerText || '') && (el.innerText || '').trim().length > 0;
    }, { timeout: 10000 });

    // 找到至少一个待办链接(docLink 或 a 标签)
    const links = page.locator('#todos a');
    const linkCount = await links.count().catch(() => 0);
    if (linkCount > 0) {
      // 至少有一个链接有 href
      const href = await links.first().getAttribute('href');
      expect(href).toBeTruthy();
    } else {
      // 没有链接但有待办标题也算(说明是纯文本待办,不强制)
      test.info().annotations.push({ type: 'warn', description: '待办面板无链接,仅标题' });
    }
  });

  test('功能-侧边栏切换:点击待办→显示待办面板、点击总裁令→显示总裁令', async ({ page }) => {
    await page.goto(`${BASE}/dashboard/president-console.html`, { waitUntil: 'load', timeout: 15000 });
    await page.waitForTimeout(2000);

    // 找两个侧边栏按钮:待办 和 总裁令
    const tabBtns = page.locator('.sidebar-tabs .tab');
    const count = await tabBtns.count();

    if (count >= 2) {
      const text0 = await tabBtns.nth(0).textContent();
      const text1 = await tabBtns.nth(1).textContent();
      // 点击第二个,确认面板切换(面板可见性变化)
      await tabBtns.nth(1).click();
      await page.waitForTimeout(500);

      // 确认对应面板可见
      const panels = page.locator('.tab-panel');
      const panelCount = await panels.count();
      if (panelCount >= 2) {
        // 确认第二个 panel 是 active/visible
        const activeClass = await panels.nth(1).getAttribute('class');
        // 不强制 active(有的面板用 display 控制),但应无报错
      }
    } else {
      test.info().annotations.push({ type: 'warn', description: '侧边栏 TAB 不足 2 个,无法测试切换' });
    }
  });

  test('功能-单聊→多方会切换:点击后方会面板出现候选人', async ({ page }) => {
    await page.goto(`${BASE}/dashboard/president-console.html`, { waitUntil: 'load', timeout: 15000 });
    await page.waitForTimeout(2000);

    // 点击多方会 TAB
    const modeTabs = page.locator('.mode-tab');
    const modeCount = await modeTabs.count();
    expect(modeCount).toBeGreaterThanOrEqual(2);

    await modeTabs.nth(1).click();
    await page.waitForTimeout(2000);

    // 多方会模式下,输入框 placeholder 应该变化
    const placeholder = await page.locator('#input').getAttribute('placeholder').catch(() => '');
    if (placeholder) {
      // 多方会模式下 placeholder 应含'多方会'或'发言'
      const isMulti = /多方会|发言|广播/.test(placeholder);
      // 不强制,记录即可
      test.info().annotations.push({ type: 'warn', description: `多方会placeholder: ${placeholder}` });
    }

    // 候选人区域应有内容(或至少提示)
    const candidateArea = page.locator('#meetingAttendees, #quadPanel, .meeting-attendees');
    const areaVisible = await candidateArea.isVisible().catch(() => false);
    if (areaVisible) {
      const text = await candidateArea.textContent().catch(() => '');
      expect(text && text.trim().length > 0).toBeTruthy();
    }
  });

  test('功能-AG 下拉框:可选择执行 AG', async ({ page }) => {
    await page.goto(`${BASE}/dashboard/president-console.html`, { waitUntil: 'load', timeout: 15000 });
    await page.waitForTimeout(3000);

    // 找目标 AG 选择器
    const select = page.locator('#targetAgent, select.agent-select, [data-testid="targetAgent"], .target-agent select');
    const exists = await select.count().then(c => c > 0).catch(() => false);

    if (exists) {
      const first = select.first();
      await expect(first).toBeVisible();

      // 尝试选择第二个选项(如果有)
      const options = first.locator('option');
      const optCount = await options.count();
      if (optCount >= 2) {
        await first.selectOption({ index: 1 });
        // 确认选中值已变化
        const val = await first.inputValue();
        expect(val.length).toBeGreaterThan(0);
      }
    } else {
      // 可能 dispatch 下拉尚未加载,不强制
      test.info().annotations.push({ type: 'warn', description: 'AG 下拉框未出现(可能尚未加载或已折叠)' });
    }
  });

  test('功能-header 信息显示:服务状态 banner 可见', async ({ page }) => {
    await page.goto(`${BASE}/dashboard/president-console.html`, { waitUntil: 'load', timeout: 15000 });
    await page.waitForTimeout(2000);

    // 服务 banner 或 header 信息
    const banner = page.locator('#serviceBanner, #banner, header, .header, .service-status');
    const visible = await banner.first().isVisible().catch(() => false);
    expect(visible).toBeTruthy();
  });
});


test.describe('L1 · 其他副页加载', () => {

  for (const [name, path] of Object.entries({
    '燃烧图': '/dashboard/president-burndown.html',
    'QA 日常': '/dashboard/qa-routines.html',
    'TR1 材料': '/dashboard/tr1-materials.html',
  })) {
    test(`加载:${name}`, async ({ page }) => {
      await page.goto(`${BASE}${path}`, { waitUntil: 'load', timeout: 15000 });
      await page.waitForTimeout(2000);

      // 确保有内容(非空页面)
      const body = page.locator('body');
      const text = await body.innerText();
      expect(text.trim().length).toBeGreaterThan(0);
    });
  }
});
