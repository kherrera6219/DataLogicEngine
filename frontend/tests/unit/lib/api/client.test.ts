import { beforeEach, describe, expect, it, vi } from 'vitest';

import { isDesktopRendererRuntime, shouldUseDesktopSessionFlow } from '@/lib/runtime/policy';

vi.mock('@/lib/security/input-sanitization', () => ({
  sanitizeJsonPayload: vi.fn((value: unknown) => value),
  sanitizeTextInput: vi.fn((value: string) => value),
  sanitizeFileName: vi.fn((value: string) => value),
  validateUploadFile: vi.fn(() => ({ valid: true })),
}));

vi.mock('@/lib/runtime/policy', () => ({
  isDesktopRendererRuntime: vi.fn(() => false),
  shouldUseDesktopSessionFlow: vi.fn(() => false),
}));

vi.mock('@/lib/telemetry/client-errors', () => ({
  reportClientError: vi.fn(),
}));

vi.mock('@/lib/state/storage', () => ({
  removeLocalStorageItem: vi.fn(() => true),
}));

type MockResponseInit = {
  ok?: boolean;
  status?: number;
  statusText?: string;
  headers?: Record<string, string>;
  json?: unknown;
  text?: string;
};

function createMockResponse({
  ok = true,
  status = 200,
  statusText = 'OK',
  headers = { 'content-type': 'application/json' },
  json = undefined,
  text,
}: MockResponseInit = {}) {
  const resolvedText =
    text ?? (typeof json === 'string' ? json : json === undefined ? '' : JSON.stringify(json));

  return {
    ok,
    status,
    statusText,
    headers: new Headers(headers),
    json: vi.fn(async () => json),
    text: vi.fn(async () => resolvedText),
  } as unknown as Response;
}

async function loadClientModule() {
  vi.resetModules();
  return import('@/lib/api/client');
}

const DESKTOP_AUTH_PLACEHOLDER = 'electron-main-process-signed';

function expectDesktopAuthPlaceholderHeaders(headers: Headers): void {
  expect(headers.get('X-Desktop-Auth-Timestamp')).toBe(DESKTOP_AUTH_PLACEHOLDER);
  expect(headers.get('X-Desktop-Auth-Request-Signature')).toBe(DESKTOP_AUTH_PLACEHOLDER);
  expect(headers.get('X-Desktop-Auth-Signature')).toBe(DESKTOP_AUTH_PLACEHOLDER);
}

describe('lib/api/client', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    const runtimePolicy = vi.mocked(shouldUseDesktopSessionFlow);
    runtimePolicy.mockReturnValue(false);
    const desktopPolicy = vi.mocked(isDesktopRendererRuntime);
    desktopPolicy.mockReturnValue(false);
  });

  describe('ApiError', () => {
    it('normalizes string and structured messages', async () => {
      const { ApiError } = await loadClientModule();

      expect(new ApiError('Oops', 400).message).toBe('Oops');
      expect(new ApiError({ message: 'Primary' }, 400).message).toBe('Primary');
      expect(new ApiError({ detail: 'Fallback detail' }, 400).message).toBe('Fallback detail');
      expect(new ApiError({ msg: 'Fallback msg' }, 400).message).toBe('Fallback msg');
      expect(new ApiError({ code: 'X1' }, 400).message).toBe('{"code":"X1"}');
      expect(new ApiError(null, 400).message).toBe('Request failed');
    });
  });

  describe('buildApiUrl', () => {
    it('keeps absolute URLs and prefixes relative endpoints', async () => {
      const { API_BASE, buildApiUrl } = await loadClientModule();

      expect(buildApiUrl('https://example.com/endpoint')).toBe('https://example.com/endpoint');
      expect(buildApiUrl('/auth/check')).toBe(`${API_BASE}/auth/check`);
      expect(buildApiUrl('gateway/chat')).toBe(`${API_BASE}/gateway/chat`);
    });
  });

  describe('request', () => {
    it.each(['', '?limit=50&before=private-message'])('redacts a failed transcript read %s', async (query) => {
      const path = '/gateway/sessions/private-session/messages' + query;
      const failure = new Error('Unavailable ' + path);
      vi.stubGlobal('fetch', vi.fn().mockRejectedValue(failure));
      const { request } = await loadClientModule();
      const { reportClientError } = await import('@/lib/telemetry/client-errors');
      await expect(request(path)).rejects.toBe(failure);
      expect(reportClientError).toHaveBeenCalledTimes(1);
      const [error, context] = vi.mocked(reportClientError).mock.calls[0];
      expect(String(error)).not.toContain('private-');
      expect(context?.endpoint).toBe('/gateway/sessions/{session_id}/messages');
    });

    it('keeps queue cursors out of local error reports while propagating the request failure', async () => {
      const endpoint = '/gateway/runs?status=queued&cursor=private-job-marker';
      const failure = new Error('Unavailable ' + endpoint);
      const fetchMock = vi.fn().mockRejectedValue(failure);
      vi.stubGlobal('fetch', fetchMock);
      const { request } = await loadClientModule();
      const { reportClientError } = await import('@/lib/telemetry/client-errors');
      await expect(request(endpoint)).rejects.toBe(failure);
      expect(fetchMock.mock.calls[0][0]).toContain(endpoint);
      expect(reportClientError).toHaveBeenCalledTimes(1);
      const [error, context] = vi.mocked(reportClientError).mock.calls[0];
      expect(String(error)).not.toContain('private-job-marker');
      expect(context).toEqual({ module: 'api.request', action: 'fetch', endpoint: '/gateway/runs' });
    });

    it('unwraps JSON data responses for GET requests', async () => {
      const fetchMock = vi.fn().mockResolvedValue(
        createMockResponse({ json: { data: { id: 1, name: 'demo' } } }),
      );
      vi.stubGlobal('fetch', fetchMock);

      const { request } = await loadClientModule();
      await expect(request('/demo')).resolves.toEqual({ id: 1, name: 'demo' });
      expect(fetchMock).toHaveBeenCalledWith(
        expect.stringContaining('/demo'),
        expect.objectContaining({ credentials: 'include' }),
      );
      const headers = new Headers(fetchMock.mock.calls[0][1].headers as HeadersInit);
      expect(headers.get('X-Correlation-ID')).toMatch(
        /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i,
      );
    });

    it('adds a CSRF token to mutation requests and sanitizes JSON payloads', async () => {
      const fetchMock = vi
        .fn()
        .mockResolvedValueOnce(
          createMockResponse({ json: { data: { csrf_token: 'csrf-token-1' } } }),
        )
        .mockResolvedValueOnce(createMockResponse({ json: { data: { saved: true } } }));
      vi.stubGlobal('fetch', fetchMock);

      const { request } = await loadClientModule();
      const { sanitizeJsonPayload } = await import('@/lib/security/input-sanitization');

      await expect(
        request('/settings/save', {
          method: 'POST',
          body: JSON.stringify({ prompt: 'hello' }),
        }),
      ).resolves.toEqual({ saved: true });

      expect(sanitizeJsonPayload).toHaveBeenCalledWith({ prompt: 'hello' });

      const mutationHeaders = fetchMock.mock.calls[1][1].headers as Headers;
      expect(mutationHeaders.get('Content-Type')).toBe('application/json');
      expect(mutationHeaders.get('X-CSRF-Token')).toBe('csrf-token-1');
    });

    it('adds a CSRF token to desktop mutation requests while preserving the desktop header', async () => {
      const { isDesktopRendererRuntime, shouldUseDesktopSessionFlow } = await import('@/lib/runtime/policy');
      vi.mocked(shouldUseDesktopSessionFlow).mockReturnValue(true);
      vi.mocked(isDesktopRendererRuntime).mockReturnValue(true);

      const fetchMock = vi
        .fn()
        .mockResolvedValueOnce(
          createMockResponse({ json: { data: { nonce: 'desktop-nonce' } } }),
        )
        .mockResolvedValueOnce(createMockResponse({ json: { data: { authenticated: true } } }))
        .mockResolvedValueOnce(
          createMockResponse({ json: { data: { csrf_token: 'desktop-csrf-token' } } }),
        )
        .mockResolvedValueOnce(createMockResponse({ json: { data: { saved: true } } }));
      vi.stubGlobal('fetch', fetchMock);

      const { request } = await loadClientModule();

      await expect(
        request('/gateway/keys', {
          method: 'POST',
          body: JSON.stringify({ provider: 'google', key: 'provider-key', model: 'gemini-4-carbon' }),
        }),
      ).resolves.toEqual({ saved: true });

      expect(fetchMock.mock.calls[0][0]).toContain('/auth/desktop/challenge');
      expect(fetchMock.mock.calls[1][0]).toContain('/auth/desktop/auto-login');
      expect(fetchMock.mock.calls[2][0]).toContain('/auth/csrf-token');
      const challengeHeaders = new Headers(fetchMock.mock.calls[0][1].headers as HeadersInit);
      expect(challengeHeaders.get('X-DataLogic-Desktop')).toBe('true');
      expectDesktopAuthPlaceholderHeaders(challengeHeaders);
      const loginHeaders = new Headers(fetchMock.mock.calls[1][1].headers as HeadersInit);
      expect(loginHeaders.get('X-DataLogic-Desktop')).toBe('true');
      expect(loginHeaders.get('X-Desktop-Auth-Nonce')).toBe('desktop-nonce');
      expectDesktopAuthPlaceholderHeaders(loginHeaders);
      const csrfHeaders = new Headers(fetchMock.mock.calls[2][1].headers as HeadersInit);
      expect(csrfHeaders.get('X-DataLogic-Desktop')).toBe('true');
      expectDesktopAuthPlaceholderHeaders(csrfHeaders);
      const mutationHeaders = new Headers(fetchMock.mock.calls[3][1].headers as HeadersInit);
      expect(mutationHeaders.get('X-DataLogic-Desktop')).toBe('true');
      expectDesktopAuthPlaceholderHeaders(mutationHeaders);
      expect(mutationHeaders.get('X-CSRF-Token')).toBe('desktop-csrf-token');
    });

    it('preserves a governed 403 without retrying the desktop chat POST or refreshing its session', async () => {
      vi.mocked(shouldUseDesktopSessionFlow).mockReturnValue(true);
      vi.mocked(isDesktopRendererRuntime).mockReturnValue(true);
      const denial = {
        error: 'Daily token accounting unavailable',
        code: 'GOVERNANCE_BLOCK',
        run_id: 'blocked-at-admission',
        status: 'policy_block',
        failure: {
          kind: 'policy_block', code: 'GOVERNANCE_BLOCK', stage: 'admission',
          message: 'Daily token accounting unavailable', retryable: false, details: {},
        },
      };
      const fetchMock = vi.fn()
        .mockResolvedValueOnce(createMockResponse({ status: 403, ok: false, json: denial }));
      vi.stubGlobal('fetch', fetchMock);
      const { request, ApiError } = await loadClientModule();
      const result = request('/gateway/chat', {
        method: 'POST', headers: { 'X-CSRF-Token': 'current-token' }, body: '{}',
      });
      await expect(result).rejects.toBeInstanceOf(ApiError);
      await expect(result).rejects.toMatchObject({ status: 403, message: denial.error, payload: denial });
      expect(fetchMock).toHaveBeenCalledTimes(1);
      expect(fetchMock.mock.calls[0][0]).toContain('/gateway/chat');
    });

    it('retries chat on a CSRF denial and preserves the actual result of that retry', async () => {
      const fetchMock = vi.fn()
        .mockResolvedValueOnce(createMockResponse({ status: 403, ok: false, json: { error: 'Invalid CSRF token' } }))
        .mockResolvedValueOnce(createMockResponse({ json: { data: { csrf_token: 'refreshed-token' } } }))
        .mockResolvedValueOnce(createMockResponse({ json: { data: { response: 'Written answer' } } }));
      vi.stubGlobal('fetch', fetchMock);
      const { request } = await loadClientModule();
      await expect(request('/gateway/chat', {
        method: 'POST', headers: { 'X-CSRF-Token': 'expired-token' }, body: '{}',
      })).resolves.toEqual({ response: 'Written answer' });
      expect(fetchMock).toHaveBeenCalledTimes(3);
      expect(fetchMock.mock.calls[1][0]).toContain('/auth/csrf-token');
      expect(fetchMock.mock.calls[2][1].headers.get('X-CSRF-Token')).toBe('refreshed-token');
    });

    it('retries a mutation after a CSRF refresh on 403', async () => {
      const fetchMock = vi
        .fn()
        .mockResolvedValueOnce(
          createMockResponse({ json: { data: { csrf_token: 'csrf-token-1' } } }),
        )
        .mockResolvedValueOnce(
          createMockResponse({
            ok: false,
            status: 403,
            statusText: 'Forbidden',
            json: { message: 'csrf expired' },
          }),
        )
        .mockResolvedValueOnce(
          createMockResponse({ json: { data: { csrf_token: 'csrf-token-2' } } }),
        )
        .mockResolvedValueOnce(createMockResponse({ json: { data: { retried: true } } }));
      vi.stubGlobal('fetch', fetchMock);

      const { request } = await loadClientModule();

      await expect(
        request('/settings/update', { method: 'PATCH', body: JSON.stringify({ ok: true }) }),
      ).resolves.toEqual({ retried: true });

      const retriedHeaders = fetchMock.mock.calls[3][1].headers as Headers;
      expect(retriedHeaders.get('X-CSRF-Token')).toBe('csrf-token-2');
    });

    it('does not force a content-type for FormData uploads', async () => {
      const fetchMock = vi.fn().mockResolvedValue(createMockResponse({ json: { data: { ok: true } } }));
      vi.stubGlobal('fetch', fetchMock);

      const { request } = await loadClientModule();
      const body = new FormData();
      body.append('file', new Blob(['hello']), 'demo.txt');

      await request('/upload', { method: 'POST', body });

      const headers = new Headers(fetchMock.mock.calls[0][1].headers as HeadersInit);
      expect(headers.has('Content-Type')).toBe(false);
    });

    it('supports desktop auto-login nonce injection for explicit desktop auth calls', async () => {
      const { isDesktopRendererRuntime, shouldUseDesktopSessionFlow } = await import('@/lib/runtime/policy');
      vi.mocked(shouldUseDesktopSessionFlow).mockReturnValue(true);
      vi.mocked(isDesktopRendererRuntime).mockReturnValue(true);

      const fetchMock = vi
        .fn()
        .mockResolvedValueOnce(
          createMockResponse({ json: { data: { nonce: 'desktop-nonce' } } }),
        )
        .mockResolvedValueOnce(createMockResponse({ json: { data: { authenticated: true } } }));
      vi.stubGlobal('fetch', fetchMock);

      const { request } = await loadClientModule();

      await request('/auth/desktop/auto-login', { method: 'POST' });

      const challengeHeaders = new Headers(fetchMock.mock.calls[0][1].headers as HeadersInit);
      expect(challengeHeaders.get('X-DataLogic-Desktop')).toBe('true');
      expectDesktopAuthPlaceholderHeaders(challengeHeaders);
      const headers = new Headers(fetchMock.mock.calls[1][1].headers as HeadersInit);
      expect(headers.get('X-DataLogic-Desktop')).toBe('true');
      expect(headers.get('X-Desktop-Auth-Nonce')).toBe('desktop-nonce');
      expectDesktopAuthPlaceholderHeaders(headers);
    });

    it('retries the original request after desktop session recovery', async () => {
      const { isDesktopRendererRuntime, shouldUseDesktopSessionFlow } = await import('@/lib/runtime/policy');
      vi.mocked(shouldUseDesktopSessionFlow).mockReturnValue(true);
      vi.mocked(isDesktopRendererRuntime).mockReturnValue(true);

      const fetchMock = vi
        .fn()
        .mockResolvedValueOnce(
          createMockResponse({ json: { data: { nonce: 'initial-nonce' } } }),
        )
        .mockResolvedValueOnce(createMockResponse({ json: { data: { ok: true } } }))
        .mockResolvedValueOnce(
          createMockResponse({ json: { data: { csrf_token: 'stale-desktop-csrf' } } }),
        )
        .mockResolvedValueOnce(
          createMockResponse({
            ok: false,
            status: 401,
            statusText: 'Unauthorized',
            json: { message: 'expired' },
          }),
        )
        .mockResolvedValueOnce(
          createMockResponse({ json: { data: { nonce: 'recovery-nonce' } } }),
        )
        .mockResolvedValueOnce(createMockResponse({ json: { data: { ok: true } } }))
        .mockResolvedValueOnce(
          createMockResponse({ json: { data: { csrf_token: 'recovered-desktop-csrf' } } }),
        )
        .mockResolvedValueOnce(createMockResponse({ json: { data: { recovered: true } } }));
      vi.stubGlobal('fetch', fetchMock);

      const { request } = await loadClientModule();

      await expect(request('/chat/send', { method: 'POST', body: JSON.stringify({ q: 'hello' }) })).resolves.toEqual({
        recovered: true,
      });

      expect(fetchMock.mock.calls[1][0]).toContain('/auth/desktop/auto-login');
      const initialChallengeHeaders = new Headers(fetchMock.mock.calls[0][1].headers as HeadersInit);
      expectDesktopAuthPlaceholderHeaders(initialChallengeHeaders);
      const initialLoginHeaders = new Headers(fetchMock.mock.calls[1][1].headers as HeadersInit);
      expect(initialLoginHeaders.get('X-Desktop-Auth-Nonce')).toBe('initial-nonce');
      expectDesktopAuthPlaceholderHeaders(initialLoginHeaders);
      expect(fetchMock.mock.calls[5][0]).toContain('/auth/desktop/auto-login');
      const recoveryChallengeHeaders = new Headers(fetchMock.mock.calls[4][1].headers as HeadersInit);
      expectDesktopAuthPlaceholderHeaders(recoveryChallengeHeaders);
      const recoveryHeaders = new Headers(fetchMock.mock.calls[5][1].headers as HeadersInit);
      expect(recoveryHeaders.get('X-Desktop-Auth-Nonce')).toBe('recovery-nonce');
      expectDesktopAuthPlaceholderHeaders(recoveryHeaders);
      const recoveredCsrfHeaders = new Headers(fetchMock.mock.calls[6][1].headers as HeadersInit);
      expectDesktopAuthPlaceholderHeaders(recoveredCsrfHeaders);
      const retriedHeaders = new Headers(fetchMock.mock.calls[7][1].headers as HeadersInit);
      expectDesktopAuthPlaceholderHeaders(retriedHeaders);
      expect(retriedHeaders.get('X-CSRF-Token')).toBe('recovered-desktop-csrf');
    });

    it('clears the session and throws when auth check returns 403', async () => {
      const fetchMock = vi.fn().mockResolvedValue(
        createMockResponse({
          ok: false,
          status: 403,
          statusText: 'Forbidden',
          json: { message: 'forbidden' },
        }),
      );
      vi.stubGlobal('fetch', fetchMock);

      const { request } = await loadClientModule();
      const { removeLocalStorageItem } = await import('@/lib/state/storage');

      await expect(request('/auth/check')).rejects.toThrow('Session expired. Please re-authenticate.');
      expect(removeLocalStorageItem).toHaveBeenCalledWith('user-session');
    });

    it('does not treat provider test failures as session expiration', async () => {
      const fetchMock = vi.fn().mockResolvedValue(
        createMockResponse({
          ok: false,
          status: 401,
          statusText: 'Unauthorized',
          json: { error: { message: 'Invalid API key' } },
        }),
      );
      vi.stubGlobal('fetch', fetchMock);

      const { request } = await loadClientModule();
      await expect(request('/gateway/providers/openai/test')).rejects.toMatchObject({
        status: 401,
        message: 'Invalid API key',
      });
    });

    it('reports a rejected provider key without repeating chat or clearing the desktop session', async () => {
      vi.mocked(shouldUseDesktopSessionFlow).mockReturnValue(true);
      const payload = { code: 'INVALID_API_KEY', error: 'Provider refused the key', run_id: 'run-test' };
      const fetchMock = vi.fn().mockResolvedValue(createMockResponse({ status: 401, ok: false, json: payload }));
      vi.stubGlobal('fetch', fetchMock);
      const { request } = await loadClientModule();
      const { removeLocalStorageItem } = await import('@/lib/state/storage');
      await expect(request('/gateway/chat', { method: 'POST', headers: { 'X-CSRF-Token': 'ok' } }))
        .rejects.toMatchObject({ status: 401, payload });
      expect(fetchMock).toHaveBeenCalledTimes(1);
      expect(removeLocalStorageItem).not.toHaveBeenCalled();
    });

    it('preserves the quota response and retry delay after genuine chat session recovery', async () => {
      vi.mocked(shouldUseDesktopSessionFlow).mockReturnValue(true);
      const quota = { code: 'DAILY_LIMIT', error: 'Quota exceeded' };
      const fetchMock = vi.fn()
        .mockResolvedValueOnce(createMockResponse({ status: 401, ok: false, json: { code: 'AUTHENTICATION_REQUIRED', error: 'Expired' } }))
        .mockResolvedValueOnce(createMockResponse({ json: { nonce: 'nonce' } }))
        .mockResolvedValueOnce(createMockResponse({ json: { authenticated: true } }))
        .mockResolvedValueOnce(createMockResponse({ json: { csrf_token: 'new' } }))
        .mockResolvedValueOnce(createMockResponse({ status: 429, ok: false, json: quota, headers: { 'Retry-After': '15' } }));
      vi.stubGlobal('fetch', fetchMock);
      const { request } = await loadClientModule();
      const body = JSON.stringify({ request_id: 'same-request' });
      await expect(request('/gateway/chat', { method: 'POST', headers: { 'X-CSRF-Token': 'old' }, body }))
        .rejects.toMatchObject({ status: 429, payload: quota, retryAfter: '15' });
      expect(fetchMock).toHaveBeenCalledTimes(5);
      expect(fetchMock.mock.calls[4][1].body).toBe(body);
    });

    it('preserves structured non-OK payloads on ApiError', async () => {
      const errorPayload = {
        error: 'Gateway failed',
        run_id: 'run-fail-001',
        audit_trail: {
          decision_path: '/api/v1/trace/runs/run-fail-001/decision',
          complete_trace_url: '/api/v1/trace/runs/run-fail-001',
          download_url: '/api/v1/trace/runs/run-fail-001/download',
        },
        provider_used: 'openai',
        model_used: 'gpt-5',
      };
      const fetchMock = vi.fn().mockResolvedValue(
        createMockResponse({
          ok: false,
          status: 503,
          statusText: 'Service Unavailable',
          json: errorPayload,
        }),
      );
      vi.stubGlobal('fetch', fetchMock);

      const { request } = await loadClientModule();
      await expect(
        request('/gateway/chat', {
          method: 'POST',
          headers: { 'X-CSRF-Token': 'csrf-token' },
          body: JSON.stringify({ messages: [] }),
        }),
      ).rejects.toMatchObject({
        status: 503,
        message: 'Gateway failed',
        payload: errorPayload,
      });
    });

    it('parses detail arrays and nested error codes from failed responses', async () => {
      const fetchMock = vi
        .fn()
        .mockResolvedValueOnce(
          createMockResponse({
            ok: false,
            status: 422,
            statusText: 'Unprocessable Entity',
            json: { detail: [{ msg: 'Validation error from array' }] },
          }),
        )
        .mockResolvedValueOnce(
          createMockResponse({
            ok: false,
            status: 500,
            statusText: 'Server Error',
            json: { error: { code: 'SERVER_FAILURE' } },
          }),
        );
      vi.stubGlobal('fetch', fetchMock);

      const { request } = await loadClientModule();
      await expect(request('/validation')).rejects.toMatchObject({
        message: 'Validation error from array',
        status: 422,
      });
      await expect(request('/server')).rejects.toMatchObject({
        message: 'SERVER_FAILURE',
        status: 500,
      });
    });

    it('falls back to response text and transforms failed-to-fetch errors', async () => {
      const fetchMock = vi
        .fn()
        .mockResolvedValueOnce(
          createMockResponse({
            ok: false,
            status: 503,
            statusText: 'Unavailable',
            headers: { 'content-type': 'text/plain' },
            text: 'Service unavailable now',
          }),
        )
        .mockRejectedValueOnce(new TypeError('Failed to fetch'));
      vi.stubGlobal('fetch', fetchMock);

      const { request } = await loadClientModule();

      await expect(request('/text-error')).rejects.toMatchObject({
        message: 'Service unavailable now',
        status: 503,
      });
      await expect(request('/offline')).rejects.toThrow('Failed to fetch from API');
    });

    it('returns 204 and plain text responses correctly', async () => {
      const fetchMock = vi
        .fn()
        .mockResolvedValueOnce(
          createMockResponse({ json: { data: { csrf_token: 'delete-csrf-token' } } }),
        )
        .mockResolvedValueOnce(createMockResponse({ status: 204, json: null }))
        .mockResolvedValueOnce(
          createMockResponse({
            headers: { 'content-type': 'text/plain' },
            json: undefined,
            text: 'plain response',
          }),
        );
      vi.stubGlobal('fetch', fetchMock);

      const { request } = await loadClientModule();

      await expect(request('/delete', { method: 'DELETE' })).resolves.toBeUndefined();
      await expect(request('/plain')).resolves.toBe('plain response');
    });

    it('respects disabled strict sanitization and sanitizes invalid JSON as text', async () => {
      vi.stubEnv(
        'NEXT_PUBLIC_FEATURE_FLAGS',
        JSON.stringify({ strictInputSanitization: false }),
      );

      const fetchMock = vi.fn().mockResolvedValue(createMockResponse({ json: { data: { ok: true } } }));
      vi.stubGlobal('fetch', fetchMock);

      let client = await loadClientModule();
      const sanitizers = await import('@/lib/security/input-sanitization');

      await client.request('/raw', { method: 'POST', body: '  keep raw  ' });
      expect(sanitizers.sanitizeTextInput).not.toHaveBeenCalled();

      vi.clearAllMocks();
      vi.stubEnv(
        'NEXT_PUBLIC_FEATURE_FLAGS',
        JSON.stringify({ strictInputSanitization: true }),
      );
      client = await loadClientModule();
      vi.stubGlobal('fetch', vi.fn().mockResolvedValue(createMockResponse({ json: { data: { ok: true } } })));

      await client.request('/invalid-json', { method: 'POST', body: '{not-json' });
      expect(sanitizers.sanitizeTextInput).toHaveBeenCalledWith('{not-json', { trim: false });
    });
  });
});
