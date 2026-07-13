# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: 00-health.spec.ts >> L0 · 全页 JS 语法 / 控制台零红 >> 零 JS 运行时错: /dashboard/qa-routines.html
- Location: spec/00-health.spec.ts:24:9

# Error details

```
Error: expect(received).toEqual(expected) // deep equality

- Expected  - 1
+ Received  + 3

- Array []
+ Array [
+   "Unexpected token '<', \"<!DOCTYPE \"... is not valid JSON",
+ ]
```

# Page snapshot

```yaml
- generic [active] [ref=e1]:
  - generic [ref=e2]:
    - heading "QA 例行工作状态" [level=1] [ref=e3]
    - paragraph [ref=e4]: 每日构建 · 自动测试 · 冒烟 · 门禁 · 架构一致性（自动 + 手工）
    - generic [ref=e5]:
      - link "← 里程碑燃尽" [ref=e6] [cursor=pointer]:
        - /url: president-burndown.html
      - link "TR1 材料" [ref=e7] [cursor=pointer]:
        - /url: tr1-materials.html
      - link "QA 基线文档" [ref=e8] [cursor=pointer]:
        - /url: ../docs/03-ipd/QA与工程门禁基线_V1.md
      - button "刷新状态" [ref=e9] [cursor=pointer]
    - paragraph [ref=e10]: 加载中…
  - generic [ref=e11]:
    - heading "架构一致性 L0–L3 能保什么？（4+1 视图）" [level=3] [ref=e12]
    - paragraph
  - contentinfo [ref=e13]:
    - text: 真源
    - code [ref=e14]: data/qa-routine-status.json
    - text: · 同步
    - code [ref=e15]: python3 scripts/qa-routine-sync.py
```

# Test source

```ts
  1  | import { test, expect } from '@playwright/test';
  2  | 
  3  | /* ============================================
  4  |    JS 语法检查 —— 遍历所有 dashboard 页面,
  5  |    确保浏览器控制台零 SyntaxError。
  6  |    这就抓得到 const dispatchProgressEl 那类 bug。
  7  |    ============================================ */
  8  | 
  9  | const DASHBOARD_PAGES = [
  10 |   '/dashboard/president-console.html',
  11 |   '/dashboard/president-burndown.html',
  12 |   '/dashboard/qa-routines.html',
  13 |   '/dashboard/reviews.html',
  14 |   '/dashboard/md-viewer.html',
  15 |   '/dashboard/tr1-materials.html',
  16 |   '/dashboard/issues.html',
  17 |   '/dashboard/team-admin.html',
  18 |   '/dashboard/work-orders-overview.html',
  19 | ];
  20 | 
  21 | test.describe('L0 · 全页 JS 语法 / 控制台零红', () => {
  22 | 
  23 |   for (const pagePath of DASHBOARD_PAGES) {
  24 |     test(`零 JS 运行时错: ${pagePath}`, async ({ page }) => {
  25 |       const runtimeErrors: string[] = [];
  26 |       const missingResources: string[] = [];
  27 | 
  28 |       page.on('pageerror', (err) => runtimeErrors.push(err.message));
  29 |       page.on('console', (msg) => {
  30 |         if (msg.type() === 'error') {
  31 |           // 区分 404 资源缺失(另一类问题)和真 JS 错
  32 |           if (msg.text().includes('404') || msg.text().includes('Failed to load resource'))
  33 |             missingResources.push(msg.text());
  34 |           else
  35 |             runtimeErrors.push(msg.text());
  36 |         }
  37 |       });
  38 | 
  39 |       await page.goto(pagePath, { waitUntil: 'load', timeout: 15000 });
  40 |       await page.waitForTimeout(2000);
  41 | 
  42 |       // 必须:零 JS 语法/运行时错误(这里抓到 SyntaxError/TypeError)
> 43 |       expect(runtimeErrors).toEqual([]);
     |                             ^ Error: expect(received).toEqual(expected) // deep equality
  44 |       // 可选:资源缺失情况可记录但不 BLOCK(当前阶段允许 404 已知问题)
  45 |       if (missingResources.length > 0) {
  46 |         test.info().annotations.push({
  47 |           type: 'warn',
  48 |           description: `缺失资源: ${missingResources.join(', ')}`,
  49 |         });
  50 |       }
  51 |     });
  52 |   }
  53 | });
  54 | 
  55 | 
  56 | test.describe('L0 · API health 探针', () => {
  57 | 
  58 |   test('/api/health 返回 ok', async ({ request }) => {
  59 |     const resp = await request.get('/api/health');
  60 |     expect(resp.ok()).toBeTruthy();
  61 |     const body = await resp.json();
  62 |     expect(body.ok).toBe(true);
  63 |     // 确保有版本信息(当前或占位)
  64 |     expect(body).toHaveProperty('service');
  65 |   });
  66 | 
  67 |   test('/api/president/agents 返回 AG 列表', async ({ request }) => {
  68 |     const resp = await request.get('/api/president/agents');
  69 |     expect(resp.ok()).toBeTruthy();
  70 |     const body = await resp.json();
  71 |     expect(body.agents.length).toBeGreaterThanOrEqual(1);
  72 |     // 至少应包含 VP 和若干执行 AG
  73 |     const ids = body.agents.map(a => a.memberId);
  74 |     expect(ids).toContain('human-vp');
  75 |   });
  76 | 
  77 |   test('/api/president/todos 可达', async ({ request }) => {
  78 |     const resp = await request.get('/api/president/todos');
  79 |     expect(resp.ok()).toBeTruthy();
  80 |   });
  81 | 
  82 |   test('/api/president/orders 可达', async ({ request }) => {
  83 |     const resp = await request.get('/api/president/orders');
  84 |     expect(resp.ok()).toBeTruthy();
  85 |   });
  86 | });
  87 | 
```