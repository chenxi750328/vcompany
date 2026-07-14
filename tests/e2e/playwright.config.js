// CI alignment (WO-INFRA-CI-M0-VERIFY-01 · B06-GOV-CI):
// - Runner: self-hosted labels [self-hosted, Linux, vcompany] in .github/workflows/ci.yml
// - Prerequisite: vp-dashboard.service on 127.0.0.1:18766 (integration profile)
// - BASE_URL: override via env (default http://127.0.0.1:18766); CI sets CI=true for retries/workers
// - Local simulate CI: cd tests/e2e && npx playwright test

const { defineConfig } = require('@playwright/test');

module.exports = defineConfig({
  testDir: './spec',
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  workers: process.env.CI ? 1 : undefined,
  reporter: [
    ['html', { outputFolder: '../reports/e2e-report' }],
    ['json', { outputFile: '../reports/e2e-results.json' }],
    ['line'],
  ],
  use: {
    baseURL: process.env.BASE_URL || 'http://127.0.0.1:18766',
    trace: process.env.CI ? 'on-first-retry' : 'on',
    screenshot: 'only-on-failure',
    video: process.env.CI ? 'retain-on-failure' : 'off',
  },
  projects: [
    {
      name: 'chromium',
      use: {
        browserName: 'chromium',
        launchOptions: {
          executablePath: '/usr/bin/chromium-browser',
        },
      },
    },
  ],
});
