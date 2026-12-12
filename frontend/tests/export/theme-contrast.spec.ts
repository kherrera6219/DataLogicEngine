/**
 * Colour contrast of every sidebar page in the static export, in the app's
 * Dark and Light themes, with the OS colour scheme set to the opposite.
 *
 * The app theme is a class on <html>, independent of the OS. When Tailwind's
 * dark: variant followed the OS instead, Dark mode on a light-mode Windows
 * rendered white text on white cards. axe's color-contrast rule catches that.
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
const AXE_PATH = require.resolve('axe-core/axe.min.js');

const PAGES = [
  '/', '/dashboard', '/chat', '/projects', '/simulations', '/mcp', '/knowledge', '/graph', '/runs',
  '/truth-engine', '/analytics', '/algorithms', '/admin/diagnostics', '/admin/compliance', '/settings',
  '/profile', '/about', '/legal/privacy', '/tools/history',
];

// Every page must have zero WCAG AA colour-contrast failures in both app
// themes, whatever the OS colour scheme is.

let server: http.Server;
let baseUrl = '';

test.beforeAll(async () => {
  test.skip(!fs.existsSync(path.join(OUT_DIR, 'index.html')), 'run BUILD_MODE=electron npm run build first');
  server = http.createServer((req, res) => {
    const result = resolveAppRequest(OUT_DIR, `app://-${req.url ?? '/'}`);
    if (result.kind === 'redirect') {
      res.writeHead(302, { location: result.location.replace('app://-', '') }).end();
    } else if (result.kind === 'not-found') {
      res.writeHead(404).end('Not Found');
    } else {
      res.writeHead(200, { 'content-type': result.mimeType });
      fs.createReadStream(result.filePath).pipe(res);
    }
  });
  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
  baseUrl = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
});

test.afterAll(async () => {
  await new Promise<void>((resolve) => (server ? server.close(() => resolve()) : resolve()));
});

type ContrastNode = { target: string; html: string; summary: string };

async function contrastViolations(page: Page): Promise<ContrastNode[]> {
  await page.addScriptTag({ path: AXE_PATH });
  return page.evaluate(async () => {
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const axe = (window as any).axe;
    const result = await axe.run(document, { runOnly: { type: 'rule', values: ['color-contrast'] } });
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    return result.violations.flatMap((v: any) =>
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      v.nodes.map((n: any) => ({
        target: String(n.target?.[0] ?? ''),
        html: String(n.html ?? '').slice(0, 120),
        summary: String(n.failureSummary ?? '').split('\n').slice(1, 2).join(' ').trim(),
      })),
    );
  });
}

for (const appTheme of ['dark', 'light'] as const) {
  const osScheme = appTheme === 'dark' ? 'light' : 'dark';
  test.describe(`app theme ${appTheme} on an OS in ${osScheme} mode`, () => {
    test.use({ colorScheme: osScheme });

    for (const route of PAGES) {
      test(`${route} has readable text`, async ({ page }) => {
        await installSourceApiMocks(page);
        await page.addInitScript((theme) => window.localStorage.setItem('theme', theme), appTheme);
        await page.goto(`${baseUrl}${route}`, { waitUntil: 'load' });
        await expect(page.locator('html')).toHaveClass(new RegExp(`\\b${appTheme}\\b`));
        await page.waitForTimeout(1500);
        const nodes = await contrastViolations(page);
        if (process.env.DLE_CONTRAST_REPORT) {
          fs.appendFileSync(
            process.env.DLE_CONTRAST_REPORT,
            JSON.stringify({ appTheme, route, count: nodes.length, nodes }) + '\n',
          );
        }
        expect(
          nodes.length,
          `${nodes.length} contrast failures:\n${nodes.map((n) => `${n.target} ${n.summary}`).join('\n')}`,
        ).toBe(0);
      });
    }
  });
}
