# Desktop Content-Security-Policy (UP-7.2 / SEC-13)

| Field | Value |
|---|---|
| Date | 2026-12-31 |
| Code | `frontend/electron/content-security-policy.ts`, `frontend/electron/main.ts` (`protocol.handle('app', ...)` + `onHeadersReceived`), `frontend/next.config.ts` |

## Current policy (packaged `app://` renderer)

- `default-src 'self' app:`
- `script-src 'self' app: 'sha256-...' ...` — **no `'unsafe-inline'`**.
  For every `app://` HTML response, `extractInlineScriptHashes()` in
  `frontend/electron/main.ts` computes SHA-256 digests of the page's inline
  executable `<script>` elements (Next.js/Turbopack RSC bootstrap scripts)
  without mutating HTML bytes. Non-HTML `app://` responses and all other
  packaged responses receive `script-src 'self' app:` with zero hashes and zero
  `'unsafe-inline'`.
- `style-src 'self' 'unsafe-inline' app:` (residual risk — see below).
- `connect-src` limited to self + loopback API over HTTP and WebSocket
  (`http://` and `ws://` on `localhost:5000` / `127.0.0.1:5000`, plus the
  allocated dynamic loopback port when different) + `app:`.
  The `ws:` sources carry Socket.IO live updates (Simulations, chat run
  progress); without them the renderer showed `SOCKET: OFFLINE`.
- `img-src 'self' data: app:` (no remote image origins).
- `font-src 'self' data: app:`

In unpackaged development mode (`!app.isPackaged`), only the local Next.js dev
server origin (`http://localhost:3000` / `http://127.0.0.1:3000`) retains
`'unsafe-inline'` in `script-src` for HMR. In `standalone` mode
(`BUILD_MODE !== 'electron'`), `frontend/next.config.ts` emits baseline
`X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, and
`X-Frame-Options: DENY` headers.

## Residual risk: `style-src 'unsafe-inline'` and runtime verification

- `style-src` still permits `'unsafe-inline'` because Radix UI, Recharts, and
  Tailwind runtime components apply dynamic inline `style` attributes that
  cannot be statically hashed without a custom nonce handler across SSR/export.
- Static inspection of `frontend/out` confirmed 30 HTML files, 102 unique
  inline `<script>` hashes (max 14 per page), 0 `<style>` tags, 0 inline
  `style="..."` attributes, and 0 inline `on*=` event handlers.
- Live packaged Electron click-through verification (confirming zero CSP
  violations during hydration and navigation across all routes) remains
  required before full production closure.

## Mitigations already in place

- `nodeIntegration: false`
- `contextIsolation: true`
- `sandbox: true`
- Navigation lock to `app:` / dev origin
- Window-open denied
- IPC channel allowlist + sender origin checks
- Desktop HMAC on loopback API calls

CR-B must verify and disposition the effective packaged egress boundary,
including image loads, before an enforceable no-unapproved-egress claim can be
made. No outbound destination is approved by this document.
