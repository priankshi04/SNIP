/**
 * Trash / restore (FRL5), workspace cards (FRW3).
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../components/Toast';
import { AuthProvider } from '../context/AuthContext';
import { LinksPage } from '../pages/workspace/LinksPage';
import { WorkspacesPage } from '../pages/workspace/WorkspacesPage';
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

const me = (role: string, extra: Record<string, unknown> = {}) => ({
  user_id: 'u-1',
  full_name: 'Test User',
  email: 'test@acme.in',
  tenant_id: 't-1',
  role,
  status: 'ACTIVE',
  is_email_verified: true,
  ...extra,
});

const link = (over: Record<string, unknown> = {}) => ({
  id: 'l-1',
  tenant_id: 't-1',
  workspace_id: 'ws-1',
  created_by: 'u-1',
  owner_name: 'Test User',
  destination_url: 'https://open.spotify.com/playlist/one',
  short_code: 'diwali-mix',
  is_custom_alias: true,
  title: 'Diwali playlist',
  tags: ['festive'],
  click_count: 7,
  deleted_at: null,
  created_at: '2026-12-01T10:00:00Z',
  updated_at: '2026-12-01T10:00:00Z',
  ...over,
});

describe('trash and workspace cards', () => {
  beforeEach(() => {
    localStorage.clear();
    signIn();
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('a Member moves a link to Trash and restores it from "My trash"', async () => {
    const calls: string[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? 'GET';
        calls.push(`${method} ${url}`);
        if (url.endsWith('/auth/me')) return Promise.resolve(json(me('MEMBER')));
        if (method === 'DELETE' && url.endsWith('/links/l-1')) {
          return Promise.resolve(
            json(link({ deleted_at: '2026-12-20T10:00:00Z', purge_at: '2027-01-19T10:00:00Z' }))
          );
        }
        if (method === 'POST' && url.endsWith('/links/l-1/restore')) {
          return Promise.resolve(json(link()));
        }
        if (url.endsWith('/links/workspace/ws-1/trash')) return Promise.resolve(json([]));
        if (url.endsWith('/links/workspace/ws-1')) return Promise.resolve(json([link()]));
        return Promise.resolve(json({}));
      })
    );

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

    // click count + title + tag are shown
    expect(await screen.findByText('Diwali playlist')).toBeTruthy();
    expect(screen.getByText('#festive')).toBeTruthy();
    expect(screen.getByText('7')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: /^Delete$/ }));
    expect(await screen.findByText(/410 Gone/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Move to Trash' }));

    await waitFor(() => expect(calls).toContain('DELETE /api/links/l-1'));

    fireEvent.click(await screen.findByRole('button', { name: /My trash \(1\)/ }));
    expect(await screen.findByText(/erased automatically/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /Restore/ }));

    await waitFor(() => expect(calls).toContain('POST /api/links/l-1/restore'));
    fireEvent.click(await screen.findByRole('button', { name: /Links \(1\)/ }));
    expect(await screen.findByText('Diwali playlist')).toBeTruthy();
  });

  it('a Viewer sees no Delete button and no Trash tab', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith('/auth/me')) return Promise.resolve(json(me('VIEWER')));
        if (url.endsWith('/links/workspace/ws-1')) return Promise.resolve(json([link({ created_by: 'u-9' })]));
        return Promise.resolve(json([]));
      })
    );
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
    expect(await screen.findByText('Diwali playlist')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /^Delete$/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /trash/i })).toBeNull();
  });

  it('workspace cards show link count, people count, coordinator and the role badge', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith('/auth/me')) return Promise.resolve(json(me('VIEWER')));
        if (url.endsWith('/workspaces')) {
          return Promise.resolve(
            json([
              {
                id: 'ws-1',
                tenant_id: 't-1',
                name: 'Diwali Campaign',
                description: 'Seasonal links',
                created_by: 'u-5',
                created_at: '2026-12-01T10:00:00Z',
                archived_at: null,
                link_count: 12,
                member_count: 4,
                coordinator_name: 'Arun Kumar',
                my_role: 'VIEWER',
              },
            ])
          );
        }
        return Promise.resolve(json({}));
      })
    );
    render(
      <MemoryRouter initialEntries={['/workspaces']}>
        <ToastProvider>
          <AuthProvider>
            <Routes>
              <Route path="/workspaces" element={<WorkspacesPage />} />
            </Routes>
          </AuthProvider>
        </ToastProvider>
      </MemoryRouter>
    );
    expect(await screen.findByText('Diwali Campaign')).toBeTruthy();
    expect(screen.getByText('12')).toBeTruthy();
    expect(screen.getByText('4')).toBeTruthy();
    expect(screen.getByText('Arun Kumar')).toBeTruthy();
    expect(screen.getByText('Viewer')).toBeTruthy();
  });
});
