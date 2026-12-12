import { defineConfig, devices } from '@playwright/test';

/**
 * Tests that run against the built static export (`out/`) instead of a dev
 * server. Build first: `BUILD_MODE=electron npm run build`.
 */
export default defineConfig({
  testDir: './tests/export',
  testMatch: ['**/*.spec.ts'],
  timeout: 60 * 1000,
  expect: { timeout: 10000 },
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  reporter: [['list']],
  use: {
    trace: 'off',
    screenshot: 'only-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'], channel: process.env.PLAYWRIGHT_CHANNEL || 'chrome', viewport: { width: 1440, height: 900 } } }],
});
