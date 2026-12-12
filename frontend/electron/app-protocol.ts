import * as fs from 'fs';
import * as path from 'path';

/**
 * Resolution rules for the packaged app's `app://` protocol, which serves the
 * Next.js static export in `out/`.
 *
 * Kept free of Electron imports so the rules can be unit-tested and reused by
 * the static-export navigation test.
 */

export type AppProtocolResolution =
  | { kind: 'redirect'; location: string }
  | { kind: 'file'; filePath: string; mimeType: string }
  | { kind: 'not-found' };

const MIME_TYPES: Record<string, string> = {
  '.html': 'text/html',
  '.js': 'text/javascript',
  '.mjs': 'text/javascript',
  '.css': 'text/css',
  '.json': 'application/json',
  // Next.js client-router payloads (RSC flight data and segment prefetches).
  '.txt': 'text/x-component',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.svg': 'image/svg+xml',
  '.ico': 'image/x-icon',
  '.webp': 'image/webp',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
  '.map': 'application/json',
};

export function mimeTypeFor(filePath: string): string {
  return MIME_TYPES[path.extname(filePath).toLowerCase()] ?? 'application/octet-stream';
}

/** The logical pathname of an `app://` URL, folding a non-`-` host into the path. */
export function logicalPathnameOf(url: URL): string {
  const hostSegment =
    url.hostname && url.hostname !== '-' ? `/${decodeURIComponent(url.hostname)}` : '';
  return `${hostSegment}${url.pathname || '/'}`.replace(/\/{2,}/g, '/');
}

/**
 * Next.js 16.5's client router requests segment prefetch data as one dotted
 * file name (`/admin/diagnostics/__next.admin.diagnostics.__PAGE__.txt`), but
 * `next build` with `output: 'export'` writes it as nested directories
 * (`/admin/diagnostics/__next.admin/diagnostics/__PAGE__.txt`). Map the
 * requested name onto the on-disk layout. Names with no inner dot
 * (`__next._tree.txt`, `__next.__PAGE__.txt`) are already identical.
 */
export function nestedSegmentPath(relativePath: string): string | null {
  const dir = path.posix.dirname(relativePath);
  const base = path.posix.basename(relativePath);
  const match = /^__next\.(.+)\.txt$/.exec(base);
  if (!match || !match[1].includes('.')) return null;
  const nested = `__next.${match[1].split('.').join('/')}.txt`;
  return dir === '.' ? nested : `${dir}/${nested}`;
}

function isInside(root: string, candidate: string): boolean {
  return candidate === root || candidate.startsWith(root + path.sep);
}

function existingFile(root: string, candidate: string): string | null {
  const resolved = path.resolve(candidate);
  // Security: never serve anything that escapes the export directory.
  if (!isInside(root, resolved)) return null;
  try {
    const stats = fs.statSync(resolved);
    if (stats.isFile()) return resolved;
    if (stats.isDirectory()) {
      const index = path.join(resolved, 'index.html');
      if (fs.existsSync(index) && fs.statSync(index).isFile()) return index;
    }
  } catch {
    // Not present: the caller tries the next candidate.
  }
  return null;
}

/**
 * Decide what an `app://` request returns.
 *
 * - Legacy `/projects/<id>` session links redirect to `/projects/view?id=<id>`.
 * - A path with a file extension is served only if that file exists; otherwise
 *   404. Answering a missing `.txt` or `.js` with `index.html` makes the Next.js
 *   router silently drop the navigation, which is how sidebar clicks broke.
 * - An extensionless path is a page route: `<path>`, `<path>.html`,
 *   `<path>/index.html`, then the app shell (`index.html`) as the SPA fallback.
 */
export function resolveAppRequest(outDir: string, requestUrl: string): AppProtocolResolution {
  const url = new URL(requestUrl);
  const logicalPathname = logicalPathnameOf(url);
  const segments = logicalPathname.split('/').filter(Boolean);

  if (
    segments.length === 2 &&
    segments[0] === 'projects' &&
    segments[1] !== 'view' &&
    !segments[1].startsWith('__next') &&
    path.posix.extname(segments[1]) === ''
  ) {
    const legacyId = decodeURIComponent(segments[1]);
    return { kind: 'redirect', location: `app://-/projects/view?id=${encodeURIComponent(legacyId)}` };
  }

  const root = path.resolve(outDir);
  const decoded = decodeURIComponent(logicalPathname || '/');
  const stripped = decoded.replace(/^\/+/, '').replace(/\/+$/, '');
  const normalized = path.posix
    .normalize(stripped || 'index')
    .replace(/^(\.\.(\/|$))+/, '');
  const hasExtension = path.posix.extname(normalized).length > 0;

  const candidates: string[] = [path.join(root, normalized)];
  if (hasExtension) {
    const nested = nestedSegmentPath(normalized);
    if (nested) candidates.push(path.join(root, nested));
  } else {
    candidates.push(path.join(root, `${normalized}.html`));
    candidates.push(path.join(root, normalized, 'index.html'));
    candidates.push(path.join(root, 'index.html'));
  }

  for (const candidate of candidates) {
    const found = existingFile(root, candidate);
    if (found) return { kind: 'file', filePath: found, mimeType: mimeTypeFor(found) };
  }
  return { kind: 'not-found' };
}
