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
    baseURL: 'http://127.0.0.1:18766',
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
