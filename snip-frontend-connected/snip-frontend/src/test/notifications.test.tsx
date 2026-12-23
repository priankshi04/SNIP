/** Notifications page (screen Q6): feed with unread state, Mark all as read, preferences with locked rows. */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../components/Toast';
import { AuthProvider } from '../context/AuthContext';
import { NotificationsPage } from '../pages/NotificationsPage';
import { signIn } from './helpers';

function json(body: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: { get: (n: string) => (n.toLowerCase() === 'content-type' ? 'application/json' : null) },
    text: async () => JSON.stringify(body),
    json: async () => body,
  } as unknown as Response;
}

const me = {
  user_id: 'u-1', full_name: 'Joel V', email: 'joel@acme.in', tenant_id: 't-1',
  role: 'VIEWER', status: 'ACTIVE', is_email_verified: true,
};

const item = (id: number, over: Record<string, unknown> = {}) => ({
  id, type: 'link.shared', title: `Meena shared link ${id}`, body: 'Diwali sale', link: '/shared', read: false,
  read_at: null, created_at: '2026-12-21T10:00:00Z', ...over,
});

const prefs = {
  items: [
    { event_type: 'link.shared', label: 'A link is shared with me', description: 'd', in_app: true, email: true },
    { event_type: 'link.updated', label: 'Someone edits my link', description: 'd', in_app: true, email: false },
  ],
  always_on: [{ key: 'auth.codes', label: 'Sign-in and verification codes', description: 'Always sent' }],
};

function mount() {
  render(
    <MemoryRouter initialEntries={['/notifications']}>
      <ToastProvider>
        <AuthProvider>
          <Routes>
            <Route path="/notifications" element={<NotificationsPage />} />
            <Route path="/shared" element={<div>Shared page</div>} />
          </Routes>
        </AuthProvider>
      </ToastProvider>
    </MemoryRouter>
  );
}

describe('notifications page', () => {
  beforeEach(() => {
    localStorage.clear();
    signIn();
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('shows unread items, opens one (marking it read) and marks all as read', async () => {
    const calls: string[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? 'GET';
        calls.push(`${method} ${url}`);
        if (url.endsWith('/auth/me')) return Promise.resolve(json(me));
        if (method === 'POST') return Promise.resolve(json({ updated: 2 }));
        if (url.includes('/notifications?'))
          return Promise.resolve(json({ total: 2, unread: 2, limit: 50, offset: 0, items: [item(2), item(1)] }));
        return Promise.resolve(json({}));
      })
    );
    mount();

    expect(await screen.findByText('Meena shared link 2')).toBeTruthy();
    expect(screen.getByRole('tab', { name: /Feed \(2 unread\)/ })).toBeTruthy();
    expect(screen.getAllByLabelText('Unread')).toHaveLength(2);

    fireEvent.click(screen.getByRole('button', { name: /Mark all as read/ }));
    await waitFor(() => expect(calls).toContain('POST /api/notifications/mark-all-read'));

    fireEvent.click(screen.getByText('Meena shared link 1'));
    await waitFor(() => expect(calls).toContain('POST /api/notifications/1/read'));
    expect(await screen.findByText('Shared page')).toBeTruthy();       // follows the notification's link
  });

  it('shows an empty feed kindly', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith('/auth/me')) return Promise.resolve(json(me));
        return Promise.resolve(json({ total: 0, unread: 0, limit: 50, offset: 0, items: [] }));
      })
    );
    mount();
    expect(await screen.findByText(/all caught up/)).toBeTruthy();
    expect((screen.getByRole('button', { name: /Mark all as read/ }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('preferences: toggles channels per event and shows codes as always on', async () => {
    const puts: unknown[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? 'GET';
        if (url.endsWith('/auth/me')) return Promise.resolve(json(me));
        if (url.endsWith('/notifications/preferences') && method === 'PUT') {
          puts.push(JSON.parse(String(init?.body)));
          return Promise.resolve(json({ ...prefs, items: [{ ...prefs.items[0], email: false }, prefs.items[1]] }));
        }
        if (url.endsWith('/notifications/preferences')) return Promise.resolve(json(prefs));
        return Promise.resolve(json({ total: 0, unread: 0, limit: 50, offset: 0, items: [] }));
      })
    );
    mount();
    fireEvent.click(await screen.findByRole('tab', { name: 'Preferences' }));
    expect(await screen.findByText('A link is shared with me')).toBeTruthy();
    expect(screen.getByText('Sign-in and verification codes')).toBeTruthy();
    expect(screen.getByText('Always on')).toBeTruthy();
    expect(screen.queryByLabelText('Sign-in and verification codes: by email')).toBeNull();   // no switch to turn off

    fireEvent.click(screen.getByLabelText('A link is shared with me: by email'));
    await waitFor(() => expect(puts).toEqual([{ event_type: 'link.shared', in_app: true, email: false }]));
    await waitFor(() =>
      expect((screen.getByLabelText('A link is shared with me: by email') as HTMLInputElement).checked).toBe(false)
    );
  });
});
