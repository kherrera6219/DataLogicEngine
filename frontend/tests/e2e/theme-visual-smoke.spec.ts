import { test, expect } from '@playwright/test';
import { prepareThemePage, routes, themes, verifyThemePage } from './support/theme-pages';

function sanitizeRoute(route: string): string {
  if (route === '/') return 'home';
  return route.replace(/^\//, '').replace(/[/?=&]/g, '-');
}

test.describe('Theme Visual Smoke', () => {
  test.beforeEach(async ({ page }) => prepareThemePage(page));

  for (const theme of themes) {
    for (const route of routes) {
      test(`renders ${route} in ${theme} mode`, async ({ page }) => {
        await verifyThemePage(page, route, theme);
        const fileName = `${sanitizeRoute(route)}-${theme}.png`;
        await expect(page).toHaveScreenshot(fileName, {
          fullPage: true,
          maxDiffPixelRatio: 0.01,
        });
      });
    }
  }
});
