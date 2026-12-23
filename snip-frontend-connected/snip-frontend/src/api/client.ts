
export const API_BASE =
  (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/+$/, '') ||
  '/api';

// The session itself lives in HttpOnly cookies that page JavaScript cannot read (set by the API for requests that carry
// `X-Snip-Client: web`). The only cookie JavaScript can read is the CSRF token, which every state-changing request repeats
// in the `X-CSRF-Token` header. Nothing secret is kept in localStorage any more.
const SETUP_KEY = 'snip_setup_token';
const CSRF_COOKIE = 'snip_csrf';
const SAFE_METHODS = ['GET', 'HEAD', 'OPTIONS'];

/**
 * Earlier versions kept the access and refresh tokens in localStorage. Delete any left over in this browser: a stale 30-day
 * refresh token there is exactly what the cookie sessions exist to keep away from page scripts.
 */
export function purgeLegacyTokens(): void {
  try {
    localStorage.removeItem('snip_access_token');
    localStorage.removeItem('snip_refresh_token');
  } catch {
    /* storage unavailable */
  }
}
purgeLegacyTokens();

export function readCookie(name: string): string | null {
  const hit = document.cookie
    .split(';')
    .map((c) => c.trim())
    .find((c) => c.startsWith(`${name}=`));
  return hit ? decodeURIComponent(hit.slice(name.length + 1)) : null;
}

/** True while a browser session exists: the readable CSRF cookie lives exactly as long as the session cookies. */
export function hasSession(): boolean {
  return readCookie(CSRF_COOKIE) !== null;
}

/** Headers every API call carries: the web-client marker and, for changes, the CSRF token. */
export function sessionHeaders(method: string, headers: Headers = new Headers()): Headers {
  headers.set('X-Snip-Client', 'web');
  if (!SAFE_METHODS.includes(method.toUpperCase())) {
    const csrf = readCookie(CSRF_COOKIE);
    if (csrf) headers.set('X-CSRF-Token', csrf);
  }
  return headers;
}

export class ApiError extends Error {
  status: number;
  detail: string;
  raw?: unknown;

  constructor(status: number, detail: string, raw?: unknown) {
    super(detail);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
    this.raw = raw;
  }
}

export function getStoredTokens(): { setupToken: string | null } {
  return { setupToken: sessionStorage.getItem(SETUP_KEY) };
}

/** A full session now exists (its cookies were set by the API); the one-time setup token is no longer needed. */
export function markSignedIn() {
  sessionStorage.removeItem(SETUP_KEY);
}

export function storeSetupToken(token: string) {
  sessionStorage.setItem(SETUP_KEY, token);
}

/** Ends the session on the server, which also deletes the cookies. Never throws. */
export async function endSession(): Promise<void> {
  try {
    await fetch(`${API_BASE}/auth/logout`, {
      method: 'POST',
      credentials: 'same-origin',
      headers: sessionHeaders('POST'),
    });
  } catch {
    /* offline: the cookies expire on their own */
  }
}

export function clearStoredTokens() {
  sessionStorage.removeItem(SETUP_KEY);
  // The previously selected workspace belongs to the previous user.
  localStorage.removeItem('snip_active_ws');
}

function parseErrorDetail(body: unknown, fallbackStatus: number): string {
  if (!body || typeof body !== 'object') {
    return `Request failed (${fallbackStatus})`;
  }
  const obj = body as Record<string, unknown>;
  if (typeof obj.detail === 'string') {
    return obj.detail;
  }
  if (Array.isArray(obj.detail) && obj.detail.length > 0) {
    const first = obj.detail[0] as Record<string, unknown>;
    if (first && typeof first.msg === 'string') {
      return first.msg.replace(/^Value error,\s*/i, '');
    }
  }
  if (typeof obj.message === 'string') {
    return obj.message;
  }
  return `Request failed (${fallbackStatus})`;
}

let refreshPromise: Promise<boolean> | null = null;
let onUnauthorizedCallback: (() => void) | null = null;

export function setOnUnauthorized(cb: () => void) {
  onUnauthorizedCallback = cb;
}

/** Asks the API for a new access cookie using the refresh cookie (rotated server-side). */
async function attemptSessionRefresh(): Promise<boolean> {
  if (refreshPromise) return refreshPromise;
  if (!hasSession()) return false;

  refreshPromise = (async () => {
    try {
      const res = await fetch(`${API_BASE}/auth/refresh`, {
        method: 'POST',
        credentials: 'same-origin',
        headers: sessionHeaders('POST'),
      });
      if (!res.ok) {
        clearStoredTokens();
        return false;
      }
      return true;
    } catch {
      return false;
    } finally {
      refreshPromise = null;
    }
  })();

  return refreshPromise;
}

export interface RequestOptions extends Omit<RequestInit, 'body'> {
  body?: unknown;
  auth?: boolean;
  tokenOverride?: string;
  skipRefresh?: boolean;
}

export async function apiRequest<T>(
  path: string,
  options: RequestOptions = {}
): Promise<T> {
  const {
    body,
    auth = true,
    tokenOverride,
    skipRefresh = false,
    headers: customHeaders,
    ...rest
  } = options;

  const headers = new Headers(customHeaders);
  if (body !== undefined && !(body instanceof FormData)) {
    headers.set('Content-Type', 'application/json');
  }

  sessionHeaders(rest.method ?? 'GET', headers);
  if (tokenOverride) {
    // only the one-time password-setup token is sent this way; a normal session is the cookie
    headers.set('Authorization', `Bearer ${tokenOverride}`);
  }

  const response = await fetch(`${API_BASE}${path}`, {
    ...rest,
    credentials: 'same-origin',
    headers,
    body:
      body === undefined
        ? undefined
        : body instanceof FormData
        ? body
        : JSON.stringify(body),
  });

  if (
    response.status === 401 &&
    auth &&
    !tokenOverride &&
    !skipRefresh &&
    path !== '/auth/refresh'
  ) {
    const refreshed = await attemptSessionRefresh();
    if (refreshed) {
      return apiRequest<T>(path, { ...options, skipRefresh: true });
    }
    clearStoredTokens();
    onUnauthorizedCallback?.();
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const contentType = response.headers.get('content-type') || '';
  if (contentType.includes('image/') || contentType.includes('application/octet-stream')) {
    if (!response.ok) {
      throw new ApiError(response.status, `Failed to load resource (${response.status})`);
    }
    return (await response.blob()) as unknown as T;
  }

  let parsed: unknown = null;
  const text = await response.text();
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = { detail: text };
    }
  }

  if (!response.ok) {
    throw new ApiError(
      response.status,
      parseErrorDetail(parsed, response.status),
      parsed
    );
  }

  return parsed as T;
}

export async function fetchQrBlobUrl(
  linkId: string,
  format: 'png' | 'svg' = 'png'
): Promise<string> {
  const blob = await apiRequest<Blob>(`/links/${linkId}/qr.${format}`, { method: 'GET' });
  return URL.createObjectURL(blob);
}

/** Download a file the API protects with the session cookie (CSV exports, SVG). */
export async function downloadAuthed(path: string, filename: string): Promise<void> {
  const response = await fetch(`${API_BASE}${path}`, {
    credentials: 'same-origin',
    headers: sessionHeaders('GET'),
  });
  if (!response.ok) {
    let detail = `Download failed (${response.status})`;
    try {
      const body = await response.json();
      if (typeof body?.detail === 'string') detail = body.detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(response.status, detail);
  }
  const url = URL.createObjectURL(await response.blob());
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}
