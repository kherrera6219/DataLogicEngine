/**
 * Sidebar click-through against the real static export in `out/`, served by
 * the same resolution rules the packaged app's `app://` handler uses.
 *
 * The other e2e suites run against `next dev`, which serves router payloads
 * itself, so they could not see the packaged app's failure mode: Next.js
 * requested segment data the `app://` handler did not find, received the
 * app shell instead, and silently dropped every sidebar navigation.
 *
 * Requires `BUILD_MODE=electron npm run build` first (it reads `out/`).
 */
import { expect, test, type Page } from '@playwright/test';
import * as fs from 'fs';
import * as http from 'http';
import type { AddressInfo } from 'net';
import * as path from 'path';
import { resolveAppRequest } from '../../electron/app-protocol';
import { installSourceApiMocks } from '../e2e/support/mock-source-api';

const OUT_DIR = path.resolve(__dirname, '../../out');

const SIDEBAR_LINKS: Array<{ label: string; path: string }> = [
  { label: 'Dashboard', path: '/dashboard' },
  { label: 'Governed Chat', path: '/chat' },
  { label: 'Sessions', path: '/projects' },
  { label: 'Simulations', path: '/simulations' },
  { label: 'MCP Hub', path: '/mcp' },
  { label: 'Knowledge Base', path: '/knowledge' },
  { label: 'Knowledge Graph', path: '/graph' },
  { label: 'Trace Explorer', path: '/runs' },
  { label: 'Truth Engine', path: '/truth-engine' },
  { label: 'Analytics', path: '/analytics' },
  { label: 'Algorithms', path: '/algorithms' },
  { label: 'Diagnostics', path: '/admin/diagnostics' },
  { label: 'Compliance', path: '/admin/compliance' },
  { label: 'Settings', path: '/settings' },
];

let server: http.Server;
let baseUrl = '';
// Router data or assets that came back as the app shell or as 404. Either one
// means the client router fell back (or gave up) instead of navigating in place.
const badAssetResponses: string[] = [];

test.beforeAll(async () => {
  test.skip(!fs.existsSync(path.join(OUT_DIR, 'index.html')), 'run BUILD_MODE=electron npm run build first');
  server = http.createServer((req, res) => {
    const result = resolveAppRequest(OUT_DIR, `app://-${req.url ?? '/'}`);
    if (result.kind === 'redirect') {
      res.writeHead(302, { location: result.location.replace('app://-', '') }).end();
      return;
    }
    if (result.kind === 'not-found') {
      badAssetResponses.push(`404 ${req.url}`);
      res.writeHead(404).end('Not Found');
      return;
    }
    const requestPath = new URL(req.url ?? '/', 'http://x').pathname;
    if (path.posix.extname(requestPath) && result.filePath.endsWith('index.html')) {
      badAssetResponses.push(`shell ${req.url}`);
    }
    res.writeHead(200, { 'content-type': result.mimeType });
    fs.createReadStream(result.filePath).pipe(res);
  });
  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
  baseUrl = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
});

test.afterAll(async () => {
  await new Promise<void>((resolve) => (server ? server.close(() => resolve()) : resolve()));
});

async function openHome(page: Page) {
  badAssetResponses.length = 0;
  await installSourceApiMocks(page);
  await page.goto(`${baseUrl}/`, { waitUntil: 'load' });
  await expect(page.getByRole('link', { name: 'Dashboard' }).first()).toBeVisible();
}

test.describe('static export sidebar navigation', () => {
  for (const link of SIDEBAR_LINKS) {
    test(`Home -> ${link.label} navigates client-side`, async ({ page }) => {
      await openHome(page);
      await page.locator(`aside a[href="${link.path}"]`).first().click();
      await expect(page).toHaveURL(`${baseUrl}${link.path}`, { timeout: 15_000 });
      await expect(page.getByRole('link', { name: 'Dashboard' }).first()).toBeVisible();
      expect(badAssetResponses, 'router data answered with 404 or the app shell').toEqual([]);
    });
  }

  test('one session can click through every sidebar link in turn', async ({ page }) => {
    test.setTimeout(180_000);
    await openHome(page);
    for (const link of SIDEBAR_LINKS) {
      await page.locator(`aside a[href="${link.path}"]`).first().click();
      await expect(page, `clicking ${link.label}`).toHaveURL(`${baseUrl}${link.path}`, {
        timeout: 15_000,
      });
    }
    expect(badAssetResponses, 'router data answered with 404 or the app shell').toEqual([]);
  });
});
