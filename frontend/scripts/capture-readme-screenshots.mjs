// Capture the README screenshots from the development frontend.
//
// Usage (with `npm run dev -- --hostname 127.0.0.1 --port 3104` running):
//   node scripts/capture-readme-screenshots.mjs [baseUrl]
//
// The local API is mocked with fixed sample data, so the images illustrate the
// interface only. They are not installed-product or live-provider evidence.
// No request leaves the machine: every /api/v1 call is answered in-process and
// any other non-loopback request is aborted.

import { chromium } from '@playwright/test';
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const outDir = resolve(here, '..', 'public', 'screenshots');
const base = process.argv[2] ?? 'http://127.0.0.1:3104';

const ROUTES = [
  { slug: 'dashboard', route: '/dashboard', label: 'Dashboard overview' },
  { slug: 'chat', route: '/chat', label: 'AI chat workspace' },
  { slug: 'settings-privacy', route: '/settings/privacy', label: 'Privacy controls' },
  { slug: 'cloud-services', route: '/about/cloud-services', label: 'Cloud services disclosure' },
  { slug: 'knowledge-graph', route: '/knowledge?tab=graph', label: 'Knowledge graph view' },
  { slug: 'provider-settings', route: '/settings', label: 'Settings' },
];

const healthy = { healthy: true, is_cloud: false, url: 'local' };
const RESPONSES = {
  '/auth/check': {
    authenticated: true,
    user: { id: 1, username: 'local-user', email: 'local@example.test', role: 'admin' },
  },
  '/auth/desktop/auto-login': {
    authenticated: true,
    user: { id: 1, username: 'local-user', email: 'local@example.test', role: 'admin' },
  },
  '/auth/desktop/challenge': { nonce: 'readme-capture-nonce' },
  '/gateway/providers': {
    providers: [
      { id: 'provider-openai', name: 'OpenAI', type: 'openai', model: 'gpt-6.3-astra', is_default: true },
    ],
  },
  '/settings/ai': { ai_processing_enabled: true, store_chat_history: true },
  '/storage/health': {
    mode: 'local',
    services: { postgres: healthy, redis: healthy, neo4j: healthy, vector: healthy, object: healthy },
  },
  '/storage/databases/autostart': { enabled: true },
  '/storage/cloud-config': { success: true, cloud_config: {} },
  '/user/data/summary': {
    user_id: 1,
    username: 'local-user',
    data_summary: { total_simulations: 0, simulations_by_status: {} },
    available_actions: [],
  },
  '/mcp/servers': { servers: [], runtime_servers: [] },
  '/mcp/stats': {
    stats: { total_servers: 0, active_servers: 0, total_resources: 0, total_tools: 0, active_connections: 0 },
  },
  '/gateway/sessions': { sessions: [] },
  '/gateway/offline-queue': { items: [], counts: {}, snapshot_at: '2026-12-10T00:00:00Z' },
  '/pillars': [],
  '/nodes': [],
  '/edges': [],
  '/simulations': [],
  '/analytics/overview': {
    api_requests_24h: 0,
    kg_nodes: 0,
    kg_edges: 0,
    kg_size_display: '0 B',
    validation_status: 'Not measured',
    average_validation_confidence: 'Not measured',
    validation_run_count: 0,
    failed_validation_runs: 0,
    timestamp: '2026-12-10T00:00:00Z',
  },
  '/analytics/activity': [],
  '/graph': { nodes: [], links: [] },
};

function isLoopback(url) {
  const host = new URL(url).hostname;
  return host === '127.0.0.1' || host === 'localhost' || host === '[::1]';
}

const browser = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL ?? 'chrome' });
const context = await browser.newContext({
  viewport: { width: 1440, height: 900 },
  deviceScaleFactor: 1,
  extraHTTPHeaders: { 'x-datalogic-desktop': '1' },
  colorScheme: 'dark',
});
await context.route('**/*', async (route) => {
  const url = route.request().url();
  if (!url.startsWith('http')) return route.continue();
  if (!isLoopback(url)) return route.abort();
  const { pathname } = new URL(url);
  if (!pathname.startsWith('/api/v1/')) return route.continue();
  const path = pathname.replace('/api/v1', '');
  let payload = RESPONSES[path];
  if (payload === undefined) payload = path.startsWith('/trace/runs') ? { runs: [] } : { success: true };
  return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(payload) });
});

mkdirSync(outDir, { recursive: true });
const record = { base, viewport: '1440x900', mocked_api: true, captured_at: new Date().toISOString(), routes: [] };
const page = await context.newPage();
// Hide the Next.js development overlay badge; it is not part of the product UI.
await page.addInitScript(() => {
  const style = () => {
    const el = document.createElement('style');
    el.textContent = 'nextjs-portal { display: none !important; }';
    document.documentElement.appendChild(el);
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', style);
  else style();
});
const consoleErrors = [];
page.on('console', (msg) => { if (msg.type() === 'error') consoleErrors.push(msg.text()); });
for (const entry of ROUTES) {
  await page.goto(`${base}${entry.route}`, { waitUntil: 'networkidle', timeout: 120_000 });
  await page.waitForTimeout(1500);
  const file = `${entry.slug}-1440x900.png`;
  await page.screenshot({ path: resolve(outDir, file) });
  record.routes.push({ ...entry, file: `/screenshots/${file}` });
  console.log(`captured ${file}`);
}
record.console_errors = consoleErrors.length;
writeFileSync(resolve(here, '..', '..', 'reports', 'app-readiness-screenshot-capture.json'), JSON.stringify(record, null, 2) + '\n');
await browser.close();
