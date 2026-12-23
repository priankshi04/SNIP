import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  apiRequest,
  endSession,
  hasSession,
  purgeLegacyTokens,
  readCookie,
  setOnUnauthorized,
  sessionHeaders,
} from '../api/client';
import { signIn } from './helpers';

type Call = { url: string; init: RequestInit };

function json(status: number, body: unknown = {}) {
  return new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
}

describe('session cookies and CSRF in the API client', () => {
  let calls: Call[];
  let replies: Response[];

  beforeEach(() => {
    localStorage.clear();
    calls = [];
    replies = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init: RequestInit) => {
        calls.push({ url, init });
        return replies.shift() ?? json(200);
      })
    );
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    setOnUnauthorized(() => {});
  });

  const header = (c: Call, name: string) => new Headers(c.init.headers).get(name);

  it('marks every call as the web client and sends cookies, but no Authorization header', async () => {
    signIn();
    await apiRequest('/auth/me');
    expect(header(calls[0], 'X-Snip-Client')).toBe('web');
    expect(header(calls[0], 'Authorization')).toBeNull();
    expect(calls[0].init.credentials).toBe('same-origin');
  });

  it('adds the CSRF token to changes, and only to changes', async () => {
    signIn();
    await apiRequest('/links');
    await apiRequest('/links', { method: 'POST', body: { a: 1 } });
    await apiRequest('/links/1', { method: 'PATCH', body: {} });
    await apiRequest('/links/1', { method: 'DELETE' });
    expect(header(calls[0], 'X-CSRF-Token')).toBeNull();
    for (const c of calls.slice(1)) expect(header(c, 'X-CSRF-Token')).toBe('test-csrf-token');
  });

  it('keeps no token in localStorage or sessionStorage', async () => {
    signIn();
    replies.push(json(200, { access_token: '', refresh_token: '', token_type: 'cookie', expires_in: 900 }));
    await apiRequest('/auth/login', { method: 'POST', auth: false, body: { email: 'a@b.in', password: 'x' } });
    expect(localStorage.length).toBe(0);
    expect(Object.keys(sessionStorage)).not.toContain('snip_access_token');
  });

  it('on a 401 refreshes through the cookie (no body) and repeats the request once', async () => {
    signIn();
    replies.push(json(401, { detail: 'expired' }), json(200, { access_token: '' }), json(200, { ok: true }));
    const result = await apiRequest<{ ok: boolean }>('/links');
    expect(result).toEqual({ ok: true });
    expect(calls.map((c) => c.url)).toEqual(['/api/links', '/api/auth/refresh', '/api/links']);
    expect(calls[1].init.method).toBe('POST');
    expect(calls[1].init.body).toBeUndefined();
    expect(header(calls[1], 'X-CSRF-Token')).toBe('test-csrf-token');
  });

  it('when the refresh is refused the user is signed out and the page is told', async () => {
    signIn();
    const out = vi.fn();
    setOnUnauthorized(out);
    replies.push(json(401, { detail: 'expired' }), json(401, { detail: 'revoked' }), json(401, { detail: 'x' }));
    await expect(apiRequest('/links')).rejects.toMatchObject({ status: 401 });
    expect(out).toHaveBeenCalled();
    expect(calls.filter((c) => c.url.endsWith('/auth/refresh'))).toHaveLength(1);   // not retried in a loop
  });

  it('does not try to refresh when there is no session at all', async () => {
    const out = vi.fn();
    setOnUnauthorized(out);
    replies.push(json(401, { detail: 'Not authenticated' }));
    await expect(apiRequest('/auth/me')).rejects.toMatchObject({ status: 401 });
    expect(calls).toHaveLength(1);
    expect(out).toHaveBeenCalled();
  });

  it('a failed login (auth: false) is shown as an error, not retried as a refresh', async () => {
    signIn();
    replies.push(json(401, { detail: 'Invalid email or password' }));
    await expect(apiRequest('/auth/login', { method: 'POST', auth: false, body: {} })).rejects.toMatchObject({
      detail: 'Invalid email or password',
    });
    expect(calls).toHaveLength(1);
  });

  it('logging out asks the API to end the session, with the CSRF token', async () => {
    signIn();
    await endSession();
    expect(calls[0].url).toBe('/api/auth/logout');
    expect(calls[0].init.method).toBe('POST');
    expect(header(calls[0], 'X-CSRF-Token')).toBe('test-csrf-token');
  });

  it('logging out never throws, even when the network is down', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('offline'); }));
    await expect(endSession()).resolves.toBeUndefined();
  });

  it('deletes the tokens an older version left in localStorage', () => {
    localStorage.setItem('snip_access_token', 'old-access');
    localStorage.setItem('snip_refresh_token', 'old-refresh');
    localStorage.setItem('snip_active_ws', 'ws-1');
    purgeLegacyTokens();
    expect(localStorage.getItem('snip_access_token')).toBeNull();
    expect(localStorage.getItem('snip_refresh_token')).toBeNull();
    expect(localStorage.getItem('snip_active_ws')).toBe('ws-1');          // other settings are left alone
  });

  it('knows whether a session exists from the readable cookie only', () => {
    expect(hasSession()).toBe(false);
    signIn();
    expect(hasSession()).toBe(true);
    expect(readCookie('snip_csrf')).toBe('test-csrf-token');
    expect(sessionHeaders('GET').get('X-CSRF-Token')).toBeNull();
    expect(sessionHeaders('PUT').get('X-CSRF-Token')).toBe('test-csrf-token');
  });
});
