/**
 * Regression tests for "nobody should have to paste a UUID":
 *  - Coordinators add people by searching name / email
 *  - Viewers see links shared with them automatically
 *  - Admins resend / revoke invites straight from the user list
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../components/Toast';
import { AuthProvider } from '../context/AuthContext';
import { AdminUsersPage } from '../pages/admin/AdminUsersPage';
import { PeoplePage } from '../pages/workspace/PeoplePage';
import { SharedWithMePage } from '../pages/workspace/SharedWithMePage';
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

function renderAt(path: string, route: string, ui: React.ReactElement) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <ToastProvider>
        <AuthProvider>
          <Routes>
            <Route path={route} element={ui} />
          </Routes>
        </AuthProvider>
      </ToastProvider>
    </MemoryRouter>
  );
}

function me(role: string) {
  return {
    user_id: 'u-1',
    full_name: 'Test User',
    email: 'test@acme.in',
    tenant_id: 't-1',
    role,
    status: 'ACTIVE',
    is_email_verified: true,
  };
}

describe('no UUID flows', () => {
  beforeEach(() => {
    localStorage.clear();
    signIn();
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('Coordinator finds a person by name, picks them and adds by email', async () => {
    const calls: { url: string; init?: RequestInit }[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        calls.push({ url, init });
        if (url.endsWith('/auth/me')) return Promise.resolve(json(me('COORDINATOR')));
        if (url.includes('/members/eligible')) {
          return Promise.resolve(
            json([
              { user_id: 'u-9', full_name: 'Meena S', email: 'meena@acme.in', company_role: 'MEMBER' },
            ])
          );
        }
        if (init?.method === 'POST' && url.endsWith('/workspaces/ws-1/members')) {
          return Promise.resolve(
            json(
              {
                workspace_id: 'ws-1',
                workspace_name: 'Diwali',
                user_id: 'u-9',
                full_name: 'Meena S',
                email: 'meena@acme.in',
                company_role: 'MEMBER',
                workspace_role: 'MEMBER',
                added_by_user_id: 'u-1',
                added_at: '2026-12-01T10:00:00Z',
              },
              201
            )
          );
        }
        return Promise.resolve(json([]));
      })
    );

    renderAt('/workspaces/ws-1/people', '/workspaces/:workspaceId/people', <PeoplePage />);

    // There is no UUID field anywhere.
    expect(screen.queryByText(/uuid/i)).not.toBeInTheDocument();

    const search = await screen.findByPlaceholderText(/name or email/i);
    fireEvent.change(search, { target: { value: 'mee' } });

    const option = await screen.findByRole('button', { name: /Meena S/ });
    fireEvent.click(option);

    fireEvent.click(screen.getByRole('button', { name: /Add to workspace/i }));

    await waitFor(() => {
      const post = calls.find((c) => c.init?.method === 'POST');
      expect(post).toBeTruthy();
      const body = JSON.parse(String(post!.init!.body));
      expect(body).toEqual({ email: 'meena@acme.in', workspace_role: 'MEMBER' });
    });

    // The member list shows the person's name and email, not an id.
    expect(await screen.findByText('meena@acme.in')).toBeInTheDocument();
  });

  it('Add button stays disabled until someone is picked', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) =>
        Promise.resolve(String(input).endsWith('/auth/me') ? json(me('COORDINATOR')) : json([]))
      )
    );
    renderAt('/workspaces/ws-1/people', '/workspaces/:workspaceId/people', <PeoplePage />);
    const btn = await screen.findByRole('button', { name: /Add to workspace/i });
    expect(btn).toBeDisabled();
  });

  it('Viewer sees links shared with them without pasting anything', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith('/auth/me')) return Promise.resolve(json(me('VIEWER')));
        if (url.endsWith('/links/shared-with-me')) {
          return Promise.resolve(
            json([
              {
                share_id: 's-1',
                link: {
                  id: 'l-1',
                  tenant_id: 't-1',
                  workspace_id: 'ws-1',
                  created_by: 'u-9',
                  owner_name: 'Meena S',
                  destination_url: 'https://acme.in/nl',
                  short_code: 'nl-dec',
                  is_custom_alias: true,
                  deleted_at: null,
                  created_at: '2026-12-01T10:00:00Z',
                  updated_at: '2026-12-01T10:00:00Z',
                },
                workspace_name: 'Newsletter',
                shared_by_name: 'Meena S',
                shared_at: '2026-12-02T10:00:00Z',
                expires_at: '2027-01-15T10:00:00Z',
              },
            ])
          );
        }
        return Promise.resolve(json([]));
      })
    );

    renderAt('/shared', '/shared', <SharedWithMePage />);

    expect(await screen.findByText('nl-dec', { exact: false })).toBeInTheDocument();
    expect(screen.getByText('Newsletter')).toBeInTheDocument();
    expect(screen.getAllByText(/Meena S/).length).toBeGreaterThan(0);
    expect(screen.queryByPlaceholderText(/uuid/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/paste/i)).not.toBeInTheDocument();
  });

  it('Admin resends and revokes from the list without an invitation UUID', async () => {
    const calls: { url: string; init?: RequestInit }[] = [];
    const user = (over: object) => ({
      role: 'MEMBER',
      status: 'PENDING',
      is_email_verified: false,
      last_login_at: null,
      created_at: '2026-12-01T10:00:00Z',
      invitation_id: 'i-1',
      invite_expires_at: '2026-12-13T10:00:00Z',
      ...over,
    });

    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        calls.push({ url, init });
        if (url.endsWith('/auth/me')) return Promise.resolve(json(me('ADMIN')));
        if (url.includes('/admin/users?')) {
          return Promise.resolve(
            json({
              total: 2,
              limit: 20,
              offset: 0,
              users: [
                user({ id: 'u-2', full_name: 'Meena S', email: 'meena@acme.in', invite_status: 'SENT' }),
                user({ id: 'u-3', full_name: 'Ravi P', email: 'ravi@acme.in', invite_status: 'REVOKED' }),
              ],
            })
          );
        }
        return Promise.resolve(json({ message: 'ok' }));
      })
    );

    renderAt('/admin/users', '/admin/users', <AdminUsersPage />);

    await screen.findByText('Meena S');
    // Revoked invites offer "Invite again"; sent invites offer Resend + Revoke.
    expect(screen.getByRole('button', { name: /Invite again/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /^Revoke$/ }));
    expect(screen.queryByPlaceholderText(/uuid/i)).not.toBeInTheDocument();
    fireEvent.click(await screen.findByRole('button', { name: /Revoke invite/i }));

    await waitFor(() => {
      expect(calls.some((c) => c.url.endsWith('/admin/users/u-2/revoke') && c.init?.method === 'POST')).toBe(true);
    });
  });
});
