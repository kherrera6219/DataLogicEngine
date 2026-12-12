import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { mimeTypeFor, nestedSegmentPath, resolveAppRequest } from './app-protocol';

// A miniature of `out/` as `next build` (16.5, output: 'export') writes it.
const FILES = [
  'index.html',
  '__next._tree.txt',
  '__next.__PAGE__.txt',
  'dashboard.html',
  'dashboard.txt',
  'dashboard/__next._tree.txt',
  'dashboard/__next.dashboard/__PAGE__.txt',
  'admin/diagnostics.html',
  'admin/diagnostics/__next._tree.txt',
  'admin/diagnostics/__next.admin/diagnostics/__PAGE__.txt',
  'projects.html',
  'projects/__next._tree.txt',
  'projects/__next.projects/__PAGE__.txt',
  'projects/view.html',
  '_next/static/chunks/app.js',
];

let outDir = '';
let secretFile = '';

beforeAll(() => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'dle-app-protocol-'));
  outDir = path.join(base, 'out');
  for (const rel of FILES) {
    const full = path.join(outDir, rel);
    fs.mkdirSync(path.dirname(full), { recursive: true });
    fs.writeFileSync(full, rel);
  }
  secretFile = path.join(base, 'secret.txt');
  fs.writeFileSync(secretFile, 'outside the export');
});

afterAll(() => {
  fs.rmSync(path.dirname(outDir), { recursive: true, force: true });
});

function served(url: string): string {
  const result = resolveAppRequest(outDir, url);
  if (result.kind !== 'file') throw new Error(`${url} resolved to ${result.kind}`);
  return path.relative(outDir, result.filePath).split(path.sep).join('/');
}

describe('nestedSegmentPath', () => {
  it('maps dotted segment prefetch names onto the nested export layout', () => {
    expect(nestedSegmentPath('dashboard/__next.dashboard.__PAGE__.txt')).toBe(
      'dashboard/__next.dashboard/__PAGE__.txt',
    );
    expect(nestedSegmentPath('admin/diagnostics/__next.admin.diagnostics.__PAGE__.txt')).toBe(
      'admin/diagnostics/__next.admin/diagnostics/__PAGE__.txt',
    );
  });

  it('leaves names that are already flat alone', () => {
    expect(nestedSegmentPath('dashboard/__next._tree.txt')).toBeNull();
    expect(nestedSegmentPath('__next.__PAGE__.txt')).toBeNull();
    expect(nestedSegmentPath('_next/static/chunks/app.js')).toBeNull();
  });
});

describe('resolveAppRequest', () => {
  it('serves the segment prefetch files the Next.js router asks for', () => {
    expect(served('app://-/dashboard/__next.dashboard.__PAGE__.txt?_rsc=abc')).toBe(
      'dashboard/__next.dashboard/__PAGE__.txt',
    );
    expect(served('app://-/admin/diagnostics/__next.admin.diagnostics.__PAGE__.txt')).toBe(
      'admin/diagnostics/__next.admin/diagnostics/__PAGE__.txt',
    );
    expect(served('app://-/projects/__next.projects.__PAGE__.txt')).toBe(
      'projects/__next.projects/__PAGE__.txt',
    );
    expect(served('app://-/dashboard/__next._tree.txt')).toBe('dashboard/__next._tree.txt');
  });

  it('serves router payloads as RSC, not HTML', () => {
    const result = resolveAppRequest(outDir, 'app://-/dashboard/__next.dashboard.__PAGE__.txt');
    expect(result).toMatchObject({ kind: 'file', mimeType: 'text/x-component' });
    expect(mimeTypeFor('x/app.js')).toBe('text/javascript');
  });

  it('returns 404 for a missing asset instead of the app shell', () => {
    expect(resolveAppRequest(outDir, 'app://-/simulations/__next.simulations.__PAGE__.txt')).toEqual({
      kind: 'not-found',
    });
    expect(resolveAppRequest(outDir, 'app://-/_next/static/chunks/missing.js')).toEqual({
      kind: 'not-found',
    });
  });

  it('serves page routes and falls back to the app shell for unknown routes', () => {
    expect(served('app://-/')).toBe('index.html');
    expect(served('app://-/dashboard')).toBe('dashboard.html');
    expect(served('app://-/admin/diagnostics')).toBe('admin/diagnostics.html');
    expect(served('app://-/no-such-page')).toBe('index.html');
  });

  it('redirects legacy session links but not prefetch files under /projects', () => {
    expect(resolveAppRequest(outDir, 'app://-/projects/abc-123')).toEqual({
      kind: 'redirect',
      location: 'app://-/projects/view?id=abc-123',
    });
    expect(served('app://-/projects/__next._tree.txt?_rsc=x')).toBe('projects/__next._tree.txt');
    expect(served('app://-/projects/view?id=abc')).toBe('projects/view.html');
  });

  it('never serves files outside the export directory', () => {
    const rel = path.relative(outDir, secretFile).split(path.sep).join('/');
    const result = resolveAppRequest(outDir, `app://-/${rel}`);
    expect(result.kind === 'file' && result.filePath === secretFile).toBe(false);
    expect(resolveAppRequest(outDir, 'app://-/%2e%2e/secret.txt').kind).toBe('not-found');
  });
});
