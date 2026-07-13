# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: 02-regression.spec.ts >> L2 · 已修故障回归 >> R2-根路径不该吐目录列表
- Location: spec/02-regression.spec.ts:24:7

# Error details

```
Error: expect(received).not.toContain(expected) // indexOf

Expected substring: not "Directory listing"
Received string:        "<!DOCTYPE HTML>
<html lang=\"en\">
<head>
<meta charset=\"utf-8\">
<title>Directory listing for /</title>
</head>
<body>
<h1>Directory listing for /</h1>
<hr>
<ul>
<li><a href=\".cursor/\">.cursor/</a></li>
<li><a href=\".env.delegated.local.example\">.env.delegated.local.example</a></li>
<li><a href=\".env.example\">.env.example</a></li>
<li><a href=\".git\">.git</a></li>
<li><a href=\".github/\">.github/</a></li>
<li><a href=\".gitignore\">.gitignore</a></li>
<li><a href=\".vp-brain-wake\">.vp-brain-wake</a></li>
<li><a href=\"AGENTS.md\">AGENTS.md</a></li>
<li><a href=\"CONTRIBUTING.md\">CONTRIBUTING.md</a></li>
<li><a href=\"DAILY-PLAN-TODAY.md\">DAILY-PLAN-TODAY.md</a></li>
<li><a href=\"dashboard/\">dashboard/</a></li>
<li><a href=\"data/\">data/</a></li>
<li><a href=\"docs/\">docs/</a></li>
<li><a href=\"pytest.ini\">pytest.ini</a></li>
<li><a href=\"README.md\">README.md</a></li>
<li><a href=\"scripts/\">scripts/</a></li>
<li><a href=\"tests/\">tests/</a></li>
<li><a href=\"tools/\">tools/</a></li>
</ul>
<hr>
</body>
</html>
"
```

# Page snapshot

```yaml
- generic [active] [ref=e1]:
  - heading "Directory listing for /" [level=1] [ref=e2]
  - separator [ref=e3]
  - list [ref=e4]:
    - listitem [ref=e5]:
      - link ".cursor/" [ref=e6] [cursor=pointer]:
        - /url: .cursor/
    - listitem [ref=e7]:
      - link ".env.delegated.local.example" [ref=e8] [cursor=pointer]:
        - /url: .env.delegated.local.example
    - listitem [ref=e9]:
      - link ".env.example" [ref=e10] [cursor=pointer]:
        - /url: .env.example
    - listitem [ref=e11]:
      - link ".git" [ref=e12] [cursor=pointer]:
        - /url: .git
    - listitem [ref=e13]:
      - link ".github/" [ref=e14] [cursor=pointer]:
        - /url: .github/
    - listitem [ref=e15]:
      - link ".gitignore" [ref=e16] [cursor=pointer]:
        - /url: .gitignore
    - listitem [ref=e17]:
      - link ".vp-brain-wake" [ref=e18] [cursor=pointer]:
        - /url: .vp-brain-wake
    - listitem [ref=e19]:
      - link "AGENTS.md" [ref=e20] [cursor=pointer]:
        - /url: AGENTS.md
    - listitem [ref=e21]:
      - link "CONTRIBUTING.md" [ref=e22] [cursor=pointer]:
        - /url: CONTRIBUTING.md
    - listitem [ref=e23]:
      - link "DAILY-PLAN-TODAY.md" [ref=e24] [cursor=pointer]:
        - /url: DAILY-PLAN-TODAY.md
    - listitem [ref=e25]:
      - link "dashboard/" [ref=e26] [cursor=pointer]:
        - /url: dashboard/
    - listitem [ref=e27]:
      - link "data/" [ref=e28] [cursor=pointer]:
        - /url: data/
    - listitem [ref=e29]:
      - link "docs/" [ref=e30] [cursor=pointer]:
        - /url: docs/
    - listitem [ref=e31]:
      - link "pytest.ini" [ref=e32] [cursor=pointer]:
        - /url: pytest.ini
    - listitem [ref=e33]:
      - link "README.md" [ref=e34] [cursor=pointer]:
        - /url: README.md
    - listitem [ref=e35]:
      - link "scripts/" [ref=e36] [cursor=pointer]:
        - /url: scripts/
    - listitem [ref=e37]:
      - link "tests/" [ref=e38] [cursor=pointer]:
        - /url: tests/
    - listitem [ref=e39]:
      - link "tools/" [ref=e40] [cursor=pointer]:
        - /url: tools/
  - separator [ref=e41]
```

# Test source

```ts
  1  | import { test, expect } from '@playwright/test';
  2  | 
  3  | /* ============================================
  4  |    L2 · 回归测试 —— 已发现的故障不再复发
  5  |    ============================================ */
  6  | 
  7  | const BASE = 'http://127.0.0.1:18766';
  8  | 
  9  | test.describe('L2 · 已修故障回归', () => {
  10 | 
  11 |   test('R1-const重复声明:president-console 不报 SyntaxError', async ({ page }) => {
  12 |     /* 2026-07-13 总裁发现的 dispatchProgressEl 重复声明 */
  13 |     const pageErrors: string[] = [];
  14 |     page.on('pageerror', (err) => pageErrors.push(err.message));
  15 | 
  16 |     await page.goto(`${BASE}/dashboard/president-console.html`, { waitUntil: 'load', timeout: 15000 });
  17 |     await page.waitForTimeout(2000);
  18 | 
  19 |     const syntaxErrors = pageErrors.filter(e => /SyntaxError/i.test(e) || /already.*declared/i.test(e));
  20 |     expect(syntaxErrors).toEqual([]);
  21 |     // 同时保证无可疑 JS 错误(403/404 网络请求不算)
  22 |   });
  23 | 
  24 |   test('R2-根路径不该吐目录列表', async ({ page }) => {
  25 |     /* 2026-07-13 根路径 http://127.0.0.1:18766/ 显示的是目录列表 */
  26 |     const resp = await page.goto(BASE, { timeout: 10000 });
  27 |     expect(resp?.status()).toBe(200);
  28 |     const body = await resp?.text() || '';
  29 |     // 不应包含"Directory listing"(SimpleHTTPRequestHandler 默认行为)
> 30 |     expect(body).not.toContain('Directory listing');
     |                      ^ Error: expect(received).not.toContain(expected) // indexOf
  31 |     // 应该跳转到 /dashboard/ 或返回有意义的页面
  32 |     expect(body).not.toContain('.env.delegated.local');
  33 |   });
  34 | 
  35 |   test('R3-18766 仅 IPv4:IPv6 应返回失败', async ({ request }) => {
  36 |     /* B-12 发现:service 只 listen 127.0.0.1 不 listen [::1] */
  37 |     const resp = await request.get('http://[::1]:18766/api/health').catch(e => e);
  38 |     // 预期连接被拒（=服务只绑 IPv4,当前接受此项作为约束）
  39 |     const ok = resp.ok !== undefined ? resp.ok : false;
  40 |     expect(ok).toBeFalsy();
  41 |   });
  42 | 
  43 |   test('R4-根路径 /president-console.html 应 301 跳转到 /dashboard/', async ({ request }) => {
  44 |     const resp = await request.get('/president-console.html', { maxRedirects: 0 });
  45 |     expect(resp.status()).toBe(301);
  46 |     const location = resp.headers()['location'] || '';
  47 |     expect(location).toContain('/dashboard/');
  48 |   });
  49 | });
  50 | 
```