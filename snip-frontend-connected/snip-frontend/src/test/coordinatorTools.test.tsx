/**
 * Coordinator link tools (screen C3): select rows, bulk bar, "Owner disabled" tab,
 * Reassign, and nothing of that for a Member.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../components/Toast';
import { AuthProvider } from '../context/AuthContext';
import { LinksPage } from '../pages/workspace/LinksPage';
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

const me = (role: string) => ({
  user_id: 'u-1', full_name: 'Arun Kumar', email: 'arun@acme.in', tenant_id: 't-1',
  role, status: 'ACTIVE', is_email_verified: true,
});

const link = (over: Record<string, unknown> = {}) => ({
  id: 'l-1', tenant_id: 't-1', workspace_id: 'ws-1', created_by: 'u-2', owner_name: 'Meena S',
  owner_disabled: false, destination_url: 'https://a.example/1', short_code: 'dw26', is_custom_alias: true,
  title: 'Diwali Sale', tags: [], click_count: 3, deleted_at: null,
  created_at: '2026-12-01T10:00:00Z', updated_at: '2026-12-01T10:00:00Z', ...over,
});

function mount() {
  render(
    <MemoryRouter initialEntries={['/workspaces/ws-1/links']}>
      <ToastProvider>
        <AuthProvider>
          <Routes>
            <Route path="/workspaces/:workspaceId/links" element={<LinksPage />} />
          </Routes>
        </AuthProvider>
      </ToastProvider>
    </MemoryRouter>
  );
}

describe('coordinator link tools', () => {
  beforeEach(() => {
    localStorage.clear();
    signIn();
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('shows the Owner disabled tab and Reassign, and changes the owner by name', async () => {
    const calls: { method: string; url: string; body?: unknown }[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? 'GET';
        calls.push({ method, url, body: init?.body ? JSON.parse(String(init.body)) : undefined });
        if (url.endsWith('/auth/me')) return Promise.resolve(json(me('COORDINATOR')));
        if (url.endsWith('/owner-candidates'))
          return Promise.resolve(json([{ user_id: 'u-3', full_name: 'Ravi P', email: 'ravi@acme.in', role: 'MEMBER' }]));
        if (url.endsWith('/links/bulk')) return Promise.resolve(json({ action: 'change_owner', done: 1, skipped: [] }));
        if (url.endsWith('/trash')) return Promise.resolve(json([]));
        if (url.endsWith('/links/workspace/ws-1'))
          return Promise.resolve(json([
            link(),
            link({ id: 'l-2', short_code: 'gift', title: 'Gift cards', owner_name: 'Kavya R', owner_disabled: true }),
          ]));
        return Promise.resolve(json({}));
      })
    );
    mount();

    expect(await screen.findByText('Gift cards')).toBeTruthy();
    expect(screen.getByRole('button', { name: /Owner disabled \(1\)/ })).toBeTruthy();
    expect(screen.getByText('disabled')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: /Reassign/ }));
    const select = await screen.findByLabelText('New owner');
    await screen.findByText(/Ravi P/);                       // picked by name, no ids to paste
    fireEvent.change(select, { target: { value: 'u-3' } });
    fireEvent.click(screen.getByRole('button', { name: 'Change owner' }));

    await waitFor(() =>
      expect(calls.find((c) => c.url.endsWith('/links/bulk'))?.body).toEqual({
        action: 'change_owner', link_ids: ['l-2'], user_id: 'u-3',
      })
    );
  });

  it('selecting rows shows the bulk bar with Add tag, Change owner and Move to trash', async () => {
    const calls: { method: string; url: string; body?: unknown }[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? 'GET';
        calls.push({ method, url, body: init?.body ? JSON.parse(String(init.body)) : undefined });
        if (url.endsWith('/auth/me')) return Promise.resolve(json(me('COORDINATOR')));
        if (url.endsWith('/links/bulk')) return Promise.resolve(json({ action: 'trash', done: 2, skipped: [] }));
        if (url.endsWith('/trash')) return Promise.resolve(json([]));
        if (url.endsWith('/links/workspace/ws-1'))
          return Promise.resolve(json([link(), link({ id: 'l-2', short_code: 'lamps', title: 'Brass lamps' })]));
        return Promise.resolve(json({}));
      })
    );
    mount();

    await screen.findByText('Brass lamps');
    expect(screen.queryByRole('toolbar', { name: 'Bulk actions' })).toBeNull();
    fireEvent.click(screen.getByLabelText('Select all links'));

    const bar = await screen.findByRole('toolbar', { name: 'Bulk actions' });
    expect(bar.textContent).toContain('2 selected');
    fireEvent.click(screen.getByRole('button', { name: /Move to trash/ }));
    fireEvent.click(await screen.findByRole('button', { name: 'Move to Trash' }));

    await waitFor(() =>
      expect(calls.find((c) => c.url.endsWith('/links/bulk'))?.body).toEqual({
        action: 'trash', link_ids: ['l-1', 'l-2'],
      })
    );
  });

  it('a Member gets no checkboxes, no bulk bar and no Manage tags', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith('/auth/me')) return Promise.resolve(json({ ...me('MEMBER'), user_id: 'u-2' }));
        if (url.endsWith('/links/workspace/ws-1')) return Promise.resolve(json([link()]));
        return Promise.resolve(json([]));
      })
    );
    mount();
    expect(await screen.findByText('Diwali Sale')).toBeTruthy();
    expect(screen.queryByLabelText('Select all links')).toBeNull();
    expect(screen.queryByRole('button', { name: /Manage tags/ })).toBeNull();
  });
});
