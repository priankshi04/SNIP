import type { SessionTokenResponse } from '../types/api';

export const API_BASE =
  (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/+$/, '') ||
  '/api';

const ACCESS_KEY = 'snip_access_token';
const REFRESH_KEY = 'snip_refresh_token';
const SETUP_KEY = 'snip_setup_token';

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

export function getStoredTokens(): {
  accessToken: string | null;
  refreshToken: string | null;
  setupToken: string | null;
} {
  return {
    accessToken: localStorage.getItem(ACCESS_KEY),
    refreshToken: localStorage.getItem(REFRESH_KEY),
    setupToken: sessionStorage.getItem(SETUP_KEY),
  };
}

export function storeSessionTokens(tokens: {
  access_token: string;
  refresh_token: string;
}) {
  localStorage.setItem(ACCESS_KEY, tokens.access_token);
  localStorage.setItem(REFRESH_KEY, tokens.refresh_token);
  sessionStorage.removeItem(SETUP_KEY);
}

export function storeSetupToken(token: string) {
  sessionStorage.setItem(SETUP_KEY, token);
}

export function clearStoredTokens() {
  localStorage.removeItem(ACCESS_KEY);
  localStorage.removeItem(REFRESH_KEY);
  sessionStorage.removeItem(SETUP_KEY);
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

let refreshPromise: Promise<SessionTokenResponse | null> | null = null;
let onUnauthorizedCallback: (() => void) | null = null;

export function setOnUnauthorized(cb: () => void) {
  onUnauthorizedCallback = cb;
}

async function attemptTokenRefresh(): Promise<SessionTokenResponse | null> {
  if (refreshPromise) return refreshPromise;

  const { refreshToken } = getStoredTokens();
  if (!refreshToken) return null;

  refreshPromise = (async () => {
    try {
      const res = await fetch(`${API_BASE}/auth/refresh`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: refreshToken }),
      });
      if (!res.ok) {
        clearStoredTokens();
        return null;
      }
      const data = (await res.json()) as SessionTokenResponse;
      storeSessionTokens(data);
      return data;
    } catch {
      return null;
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

  const { accessToken } = getStoredTokens();
  const tokenToUse = tokenOverride ?? (auth ? accessToken : null);
  if (tokenToUse) {
    headers.set('Authorization', `Bearer ${tokenToUse}`);
  }

  const response = await fetch(`${API_BASE}${path}`, {
    ...rest,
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
    const refreshed = await attemptTokenRefresh();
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

export async function fetchQrBlobUrl(linkId: string): Promise<string> {
  const blob = await apiRequest<Blob>(`/links/${linkId}/qr`, { method: 'GET' });
  return URL.createObjectURL(blob);
}
