import { expect, type Page } from '@playwright/test';
import { installSourceApiMocks } from './mock-source-api';
import matrix from './theme-matrix.json';

export const { routes, themes } = matrix;

export async function prepareThemePage(page: Page) {
  await installSourceApiMocks(page);

  // Reduce animation noise so screenshots are deterministic enough for smoke checks.
  await page.addInitScript(() => {
    const style = document.createElement('style');
    style.textContent = `
      *, *::before, *::after {
        animation-duration: 0s !important;
        animation-delay: 0s !important;
        transition-duration: 0s !important;
        transition-delay: 0s !important;
        scroll-behavior: auto !important;
      }
    `;
    document.head.appendChild(style);
  });
}

export async function verifyThemePage(page: Page, route: string, theme: string) {
  await page.addInitScript((selectedTheme: string) => {
    window.localStorage.setItem('theme', selectedTheme);
  }, theme);

  const response = await page.goto(route, { waitUntil: 'domcontentloaded' });
  expect(response).not.toBeNull();
  expect(response?.status(), `Unexpected HTTP status for ${route}`).toBeLessThan(400);

  await page.waitForLoadState('networkidle');
  await expect
    .poll(async () => page.evaluate((selectedTheme) => document.documentElement.classList.contains(selectedTheme), theme))
    .toBe(true);

  await expect(page.locator('body')).toBeVisible();
  expect(page.url()).not.toContain('/login');
  if (route === '/chat') {
    const title = page.getByTestId('main-chat-area').getByRole('heading', { name: 'DataLogicEngine AI Assistant' });
    await expect(title).toBeInViewport({ ratio: 1 });
    await expect.poll(() => title.locator('span').evaluate(el => el.clientWidth >= el.scrollWidth)).toBe(true);
    const composer = await page.getByRole('textbox', { name: 'Message composer' }).boundingBox();
    const send = await page.getByRole('button', { name: 'Send message' }).boundingBox();
    expect(composer).not.toBeNull();
    expect(send).not.toBeNull();
    if (composer && send) expect(composer.y + composer.height).toBeLessThanOrEqual(send.y);
  }
}
