import { sanitizeJsonPayload, sanitizeTextInput } from '@/lib/security/input-sanitization';
import { reportClientError } from '@/lib/telemetry/client-errors';
import { isDesktopRendererRuntime, shouldUseDesktopSessionFlow } from '@/lib/runtime/policy';
import { removeLocalStorageItem } from '@/lib/state/storage';

/**
 * HTTP error thrown by `request()` for non-OK responses.
 * Carries the raw HTTP `status` code so callers can map it to actionable
 * messages (e.g. 401 → "Invalid API key" on the provider-test endpoint).
 *
 * `message` is typed as `unknown` so that structural error payloads can never
 * silently coerce to "[object Object]" via the Error constructor's implicit
 * toString(). The constructor guarantees the stored message is always a
 * human-readable string while `payload` preserves the backend response for
 * callers that need trace metadata from failed gateway runs.
 */
export class ApiError extends Error {
  constructor(message: unknown, public readonly status: number, public readonly payload?: unknown, public readonly retryAfter?: string) {
    let safeMsg: string;
    if (typeof message === 'string') {
      safeMsg = message;
    } else if (message !== null && typeof message === 'object') {
      // Structured payload: prefer .message, fall back to .detail, then JSON
      const m = message as Record<string, unknown>;
      if (typeof m.message === 'string' && m.message) {
        safeMsg = m.message;
      } else if (typeof m.detail === 'string' && m.detail) {
        safeMsg = m.detail;
      } else if (typeof m.msg === 'string' && m.msg) {
        safeMsg = m.msg;
      } else {
        safeMsg = JSON.stringify(message);
      }
    } else {
      safeMsg = String(message ?? 'Request failed');
    }
    super(safeMsg);
    this.name = 'ApiError';
  }
}

const DEFAULT_API_BASE = 'http://localhost:5000/api/v1';
export const API_BASE = (process.env.NEXT_PUBLIC_API_URL || DEFAULT_API_BASE).replace(/\/$/, '');
const CSRF_TOKEN_ENDPOINT = '/auth/csrf-token';
const DESKTOP_CHALLENGE_ENDPOINT = '/auth/desktop/challenge';
// Single-mode: only the desktop local-auth handshake endpoints are CSRF-exempt.
// The legacy '/auth/login' and '/auth/register' web endpoints were removed.
const CSRF_EXEMPT_ENDPOINT_PREFIXES = [
  '/auth/desktop/challenge',
  '/auth/desktop/auto-login',
];
const ELECTRON_DESKTOP_AUTH_HEADER_PLACEHOLDER = 'electron-main-process-signed';

let csrfTokenCache: string | null = null;
let csrfTokenInFlight: Promise<string | null> | null = null;
let desktopSessionReady = false;
let desktopSessionInFlight: Promise<boolean> | null = null;

function addElectronDesktopAuthPlaceholders(headers: Headers): void {
  if (!isDesktopRendererRuntime()) {
    return;
  }

  // Electron's main process replaces these placeholders with HMAC values in
  // onBeforeSendHeaders. Declaring the names here makes Chromium include them
  // in CORS/preflight handling before the main-process rewrite happens.
  if (!headers.has('X-Desktop-Auth-Timestamp')) {
    headers.set('X-Desktop-Auth-Timestamp', ELECTRON_DESKTOP_AUTH_HEADER_PLACEHOLDER);
  }
  if (!headers.has('X-Desktop-Auth-Request-Signature')) {
    headers.set('X-Desktop-Auth-Request-Signature', ELECTRON_DESKTOP_AUTH_HEADER_PLACEHOLDER);
  }
  if (!headers.has('X-Desktop-Auth-Signature')) {
    headers.set('X-Desktop-Auth-Signature', ELECTRON_DESKTOP_AUTH_HEADER_PLACEHOLDER);
  }
}

export function buildApiUrl(endpoint: string): string {
  if (/^https?:\/\//i.test(endpoint)) {
    return endpoint;
  }

  const normalizedEndpoint = endpoint.startsWith('/') ? endpoint : `/${endpoint}`;
  return `${API_BASE}${normalizedEndpoint}`;
}

function isMutationMethod(method: string): boolean {
  return !['GET', 'HEAD', 'OPTIONS', 'TRACE'].includes(method.toUpperCase());
}

function isCsrfExemptEndpoint(endpoint: string): boolean {
  return CSRF_EXEMPT_ENDPOINT_PREFIXES.some((prefix) => endpoint.startsWith(prefix));
}

function shouldAttachCsrfToken(endpoint: string, method: string): boolean {
  return isMutationMethod(method) && !isCsrfExemptEndpoint(endpoint);
}

function extractResponseDataNode(payload: unknown): unknown {
  if (payload && typeof payload === 'object' && 'data' in payload) {
    return (payload as { data: unknown }).data;
  }
  return payload;
}

async function fetchDesktopChallengeNonce(): Promise<string | null> {
  const headers = new Headers({
    'Content-Type': 'application/json',
    'X-DataLogic-Desktop': 'true',
  });
  addElectronDesktopAuthPlaceholders(headers);

  const response = await fetch(buildApiUrl(DESKTOP_CHALLENGE_ENDPOINT), {
    method: 'POST',
    credentials: 'include',
    headers,
  });

  if (!response.ok) {
    return null;
  }

  const payload = await response.json().catch(() => null);
  if (!payload) {
    return null;
  }

  const dataNode = extractResponseDataNode(payload) as { nonce?: unknown } | null;
  if (!dataNode || typeof dataNode.nonce !== 'string') {
    return null;
  }

  return dataNode.nonce;
}

async function tryDesktopAutoLogin(): Promise<boolean> {
  const nonce = await fetchDesktopChallengeNonce().catch(() => null);
  if (!nonce) {
    return false;
  }

  const headers = new Headers({
    'Content-Type': 'application/json',
    'X-DataLogic-Desktop': 'true',
    'X-Desktop-Auth-Nonce': nonce,
  });
  addElectronDesktopAuthPlaceholders(headers);

  const response = await fetch(buildApiUrl('/auth/desktop/auto-login'), {
    method: 'POST',
    credentials: 'include',
    headers,
  });
  const authenticated = response.ok;
  if (authenticated) {
    csrfTokenCache = null;
  }
  return authenticated;
}

async function ensureDesktopSessionReady(force = false): Promise<boolean> {
  if (!force && desktopSessionReady) {
    return true;
  }

  if (desktopSessionInFlight) {
    return desktopSessionInFlight;
  }

  desktopSessionInFlight = tryDesktopAutoLogin()
    .then((authenticated) => {
      if (authenticated) {
        desktopSessionReady = true;
        csrfTokenCache = null;
      }
      return authenticated;
    })
    .catch(() => false)
    .finally(() => {
      desktopSessionInFlight = null;
    });

  return desktopSessionInFlight;
}

async function fetchCsrfToken(desktopRuntime = false): Promise<string | null> {
  if (csrfTokenCache) {
    return csrfTokenCache;
  }

  if (csrfTokenInFlight) {
    return csrfTokenInFlight;
  }

  csrfTokenInFlight = (async () => {
    const headers = new Headers({ Accept: 'application/json' });
    if (desktopRuntime) {
      headers.set('X-DataLogic-Desktop', 'true');
      addElectronDesktopAuthPlaceholders(headers);
    }

    const response = await fetch(buildApiUrl(CSRF_TOKEN_ENDPOINT), {
      method: 'GET',
      credentials: 'include',
      headers,
    });

    if (!response.ok) {
      return null;
    }

    const payload = await response.json().catch(() => null);
    if (!payload) {
      return null;
    }

    const dataNode = extractResponseDataNode(payload) as { csrf_token?: unknown } | null;
    if (!dataNode || typeof dataNode.csrf_token !== 'string') {
      return null;
    }

    csrfTokenCache = dataNode.csrf_token;
    return csrfTokenCache;
  })()
    .catch(() => null)
    .finally(() => {
      csrfTokenInFlight = null;
    });

  return csrfTokenInFlight;
}

function buildHeaders(options: RequestInit): Headers {
  const headers = new Headers(options.headers || {});
  const isFormDataBody = typeof FormData !== 'undefined' && options.body instanceof FormData;

  if (!isFormDataBody && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  if (!headers.has('X-Correlation-ID')) {
    headers.set('X-Correlation-ID', globalThis.crypto.randomUUID());
  }

  return headers;
}

function isStrictInputSanitizationEnabled(): boolean {
  const rawFlagPayload = process.env.NEXT_PUBLIC_FEATURE_FLAGS;
  if (!rawFlagPayload) {
    return true;
  }

  try {
    const parsed = JSON.parse(rawFlagPayload) as { strictInputSanitization?: unknown };
    const rawValue = parsed.strictInputSanitization;
    if (typeof rawValue === 'boolean') {
      return rawValue;
    }
    if (typeof rawValue === 'string') {
      const normalized = rawValue.trim().toLowerCase();
      if (normalized === 'false' || normalized === '0') {
        return false;
      }
      if (normalized === 'true' || normalized === '1') {
        return true;
      }
    }
    return true;
  } catch {
    return true;
  }
}

function normalizeRequestBody(body: RequestInit['body']): RequestInit['body'] {
  if (typeof body !== 'string') {
    return body;
  }

  const strictSanitizationEnabled = isStrictInputSanitizationEnabled();
  if (!strictSanitizationEnabled) {
    return body;
  }

  const trimmedBody = body.trim();
  const maybeJsonPayload = trimmedBody.startsWith('{') || trimmedBody.startsWith('[');
  if (maybeJsonPayload) {
    try {
      const parsed = JSON.parse(body) as unknown;
      return JSON.stringify(sanitizeJsonPayload(parsed));
    } catch {
      return sanitizeTextInput(body, { trim: false });
    }
  }

  return sanitizeTextInput(body, { trim: false });
}

async function parseResponse<T>(response: Response): Promise<T> {
  if (response.status === 204) {
    return undefined as T;
  }

  const contentType = response.headers?.get?.('content-type') || '';
  const canReadJson = typeof response.json === 'function';
  if (contentType.includes('application/json') || (!contentType && canReadJson)) {
    const json = await response.json().catch(() => null);
    if (json !== null) {
      return (json.data !== undefined ? json.data : json) as T;
    }
  }

  if (typeof response.text === 'function') {
    return (await response.text()) as T;
  }

  return undefined as T;
}

type ParsedErrorResponse = {
  message: string;
  payload?: unknown;
};

async function parseErrorResponse(response: Response): Promise<ParsedErrorResponse> {
  if (typeof response.json === 'function') {
    const errorData = await response.json().catch(() => null) as {
      message?: string;
      // Backend uses the envelope shape { error: { code, message } } for non-OK
      // responses. Typed as `unknown` so the runtime value is not assumed to be
      // a string — callers that pass objects would otherwise produce "[object Object]"
      // via the Error constructor's implicit toString().
      error?: unknown;
      detail?: string;
      details?: unknown;
    } | null;
    if (errorData) {
      if (typeof errorData.message === 'string' && errorData.message) {
        return { message: errorData.message, payload: errorData };
      }
      // Envelope shape: { "error": { "code": "...", "message": "..." } }
      if (errorData.error !== null && errorData.error !== undefined) {
        if (typeof errorData.error === 'string') {
          return { message: errorData.error, payload: errorData };
        }
        if (typeof errorData.error === 'object') {
          const nestedErr = errorData.error as { message?: unknown; code?: unknown };
          if (typeof nestedErr.message === 'string' && nestedErr.message) {
            return { message: nestedErr.message, payload: errorData };
          }
          if (typeof nestedErr.code === 'string' && nestedErr.code) {
            return { message: nestedErr.code, payload: errorData };
          }
        }
      }
      // `detail` can be a string, or an array of Pydantic/validation error objects
      // [{loc, msg, type}]. Guard against returning a non-string value.
      if (typeof errorData.detail === 'string' && errorData.detail) {
        return { message: errorData.detail, payload: errorData };
      }
      if (Array.isArray(errorData.detail) && errorData.detail.length > 0) {
        const firstItem = errorData.detail[0] as Record<string, unknown>;
        if (typeof firstItem.msg === 'string') {
          return { message: firstItem.msg, payload: errorData };
        }
        if (typeof firstItem.message === 'string') {
          return { message: firstItem.message, payload: errorData };
        }
        return { message: 'Validation error', payload: errorData };
      }
      if (typeof errorData.details === 'string') {
        return { message: errorData.details, payload: errorData };
      }
    }
  }

  if (typeof response.text === 'function') {
    const text = await response.text().catch(() => '');
    if (text) {
      return { message: text, payload: text };
    }
  }

  return { message: `System Error: ${response.statusText}` };
}

function failedRequest(response: Response, parsed: ParsedErrorResponse): ApiError {
  return new ApiError(parsed.message, response.status, parsed.payload, response.headers?.get('Retry-After') ?? undefined);
}

function isSessionFailure(endpoint: string, response: Response, parsed: ParsedErrorResponse): boolean {
  if (response.status === 403) return endpoint.includes('/auth/check');
  if (response.status !== 401 || /\/gateway\/providers\/[^/]+\/test/.test(endpoint)) return false;
  if (!/(?:^|\/)gateway\/chat\/?(?:[?#]|$)/.test(endpoint)) return true;
  // Only a confirmed session denial is safe to retry. The provider may also return 401.
  const payload = parsed.payload as { code?: string; error?: { code?: string } } | undefined;
  const code = payload?.code ?? payload?.error?.code;
  return code === 'AUTHENTICATION_REQUIRED' || code === 'SESSION_EXPIRED' ||
    (!code && /^(?:authentication required|session expired)\.?$/i.test(parsed.message));
}

export async function request<T>(endpoint: string, options: RequestInit = {}): Promise<T> {
  const url = buildApiUrl(endpoint);
  const desktopRuntime = shouldUseDesktopSessionFlow();
  const electronDesktopRuntime = desktopRuntime && isDesktopRendererRuntime();
  const requestMethod = (options.method || 'GET').toUpperCase();
  const headers = buildHeaders(options);
  const normalizedBody = normalizeRequestBody(options.body);
  if (desktopRuntime && !headers.has('X-DataLogic-Desktop')) {
    headers.set('X-DataLogic-Desktop', 'true');
  }
  if (electronDesktopRuntime) {
    addElectronDesktopAuthPlaceholders(headers);
  }

  if (
    desktopRuntime &&
    endpoint.includes('/auth/desktop/auto-login') &&
    !headers.has('X-Desktop-Auth-Nonce')
  ) {
    const nonce = await fetchDesktopChallengeNonce().catch(() => null);
    if (nonce) {
      headers.set('X-Desktop-Auth-Nonce', nonce);
    }
  }

  if (
    shouldAttachCsrfToken(endpoint, requestMethod) &&
    !headers.has('X-CSRF-Token')
  ) {
    if (desktopRuntime) {
      await ensureDesktopSessionReady().catch(() => false);
    }
    const csrfToken = await fetchCsrfToken(desktopRuntime).catch(() => null);
    if (csrfToken) {
      headers.set('X-CSRF-Token', csrfToken);
    }
  }

  try {
    let response = await fetch(url, {
      ...options,
      credentials: options.credentials ?? 'include',
      body: normalizedBody,
      headers,
    });

    let chatDenial: ParsedErrorResponse | undefined;
    if (
      response.status === 403 &&
      shouldAttachCsrfToken(endpoint, requestMethod)
    ) {
      // A governed admission decision is final. Refreshing CSRF and resending
      // the same turn would hide the original denial and could duplicate work.
      if (requestMethod === 'POST' && /(?:^|\/)gateway\/chat\/?(?:[?#]|$)/.test(endpoint)) {
        chatDenial = await parseErrorResponse(response);
        const payload = chatDenial.payload as { code?: string; failure?: { kind?: unknown } } | undefined;
        if (payload?.failure || !/csrf/i.test(payload?.code ?? chatDenial.message)) {
          throw failedRequest(response, chatDenial);
        }
      }
      csrfTokenCache = null;
      if (desktopRuntime) {
        await ensureDesktopSessionReady(true).catch(() => false);
      }
      const refreshedToken = await fetchCsrfToken(desktopRuntime).catch(() => null);
      if (refreshedToken) {
        chatDenial = undefined;
        headers.set('X-CSRF-Token', refreshedToken);
        response = await fetch(url, {
          ...options,
          credentials: options.credentials ?? 'include',
          body: normalizedBody,
          headers,
        });
      }
    }

    if (response.status === 401 || (response.status === 403 && endpoint.includes('/auth/check'))) {
      const denial = await parseErrorResponse(response);
      if (!isSessionFailure(endpoint, response, denial)) throw failedRequest(response, denial);
      if (desktopRuntime && !endpoint.includes('/auth/desktop/auto-login')) {
        const recovered = await ensureDesktopSessionReady(true).catch(() => false);
        if (recovered) {
          if (shouldAttachCsrfToken(endpoint, requestMethod)) {
            csrfTokenCache = null;
            const recoveredSessionToken = await fetchCsrfToken(desktopRuntime).catch(() => null);
            if (recoveredSessionToken) {
              headers.set('X-CSRF-Token', recoveredSessionToken);
            }
          }
          const retryResponse = await fetch(url, {
            ...options,
            credentials: options.credentials ?? 'include',
            body: normalizedBody,
            headers,
          });
          if (retryResponse.ok) {
            return parseResponse<T>(retryResponse);
          }
          const retryError = await parseErrorResponse(retryResponse);
          if (!isSessionFailure(endpoint, retryResponse, retryError)) {
            throw failedRequest(retryResponse, retryError);
          }
        }
      }

      if (typeof window !== 'undefined') {
        removeLocalStorageItem('user-session');
        if (!desktopRuntime) {
          window.location.href = new URL('/login?error=session_expired', window.location.href).href;
        }
      }
      throw new Error('Session expired. Please re-authenticate.');
    }

    if (!response.ok) {
      const parsedError = chatDenial ?? await parseErrorResponse(response);
      throw failedRequest(response, parsedError);
    }

    return parseResponse<T>(response);
  } catch (error) {
    // Neither a continuation nor an echoed URL should identify a job,
    // chat session or message in a local error report.
    const safeRoute = endpoint.startsWith('/gateway/runs?') ? '/gateway/runs'
      : /^\/gateway\/sessions\/[^/?]+\/messages(?:\?|$)/.test(endpoint)
        ? '/gateway/sessions/{session_id}/messages' : null;
    reportClientError(safeRoute ? new Error('Gateway list request failed') : error, {
      module: 'api.request',
      action: 'fetch',
      endpoint: safeRoute ?? endpoint,
    });
    if (
      error instanceof TypeError &&
      /failed to fetch/i.test(error.message)
    ) {
      throw new Error(
        `Failed to fetch from API (${API_BASE}). Verify backend service is running and reachable.`
      );
    }
    throw error;
  }
}
