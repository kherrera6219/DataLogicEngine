import { test } from '@playwright/test';
import { prepareThemePage, routes, themes, verifyThemePage } from './support/theme-pages';

// This source smoke exercises both themes independently of OS-specific image comparison.
test.describe('Theme navigation', () => {
  test.beforeEach(async ({ page }) => prepareThemePage(page));
  for (const theme of themes) {
    for (const route of routes) {
      test(`opens ${route} in ${theme} mode`, async ({ page }) => {
        await verifyThemePage(page, route, theme);
      });
    }
  }
});
