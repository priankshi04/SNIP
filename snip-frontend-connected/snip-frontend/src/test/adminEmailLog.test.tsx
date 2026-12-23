/** Admin "Email log" (screen Q7): rows, attempt n/4, Retry now, Retry all failed. */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../components/Toast';
import { AuthProvider } from '../context/AuthContext';
import { AdminEmailLogPage } from '../pages/admin/AdminEmailLogPage';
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

const admin = {
  user_id: 'u-1', full_name: 'Admin Person', email: 'admin@acme.in', tenant_id: 't-1',
  role: 'ADMIN', status: 'ACTIVE', is_email_verified: true,
};

const row = (over: Record<string, unknown> = {}) => ({
  id: 1, event_id: 'E1', to: 'meena@acme.in', template: 'invite', priority: 5, attempt: 4, max_attempts: 4,
  last_response: '[Errno 10061] connection refused', next_try_at: null, status: 'failed',
  sent_at: null, created_at: '2026-12-21T10:00:00Z', retryable: true, ...over,
});

describe('admin email log', () => {
  beforeEach(() => {
    localStorage.clear();
    signIn();
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('shows attempts and the last response, and retries one or all failed emails', async () => {
    const calls: string[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? 'GET';
        calls.push(`${method} ${url}`);
        if (url.endsWith('/auth/me')) return Promise.resolve(json(admin));
        if (method === 'POST' && url.endsWith('/admin/email-log/1/retry')) return Promise.resolve(json(row({ status: 'retrying' })));
        if (method === 'POST' && url.endsWith('/admin/email-log/retry-failed'))
          return Promise.resolve(json({ retried: 2, skipped: 1 }));
        if (url.includes('/admin/email-log'))
          return Promise.resolve(json({
            total: 3, failed: 2, limit: 20, offset: 0,
            items: [
              row(),
              row({ id: 2, event_id: 'E2', to: 'ravi@acme.in', last_response: '550 mailbox unavailable', attempt: 1 }),
              row({ id: 3, event_id: 'E3', to: 'arun@acme.in', template: 'otp', priority: 9, retryable: false }),
            ],
          }));
        return Promise.resolve(json({}));
      })
    );
    render(
      <MemoryRouter initialEntries={['/admin/email-log']}>
        <ToastProvider>
          <AuthProvider>
            <Routes>
              <Route path="/admin/email-log" element={<AdminEmailLogPage />} />
            </Routes>
          </AuthProvider>
        </ToastProvider>
      </MemoryRouter>
    );

    expect(await screen.findByText('meena@acme.in')).toBeTruthy();
    expect(screen.getAllByText('4 / 4').length).toBe(2);
    expect(screen.getByText('1 / 4')).toBeTruthy();
    expect(screen.getByText('550 mailbox unavailable')).toBeTruthy();
    expect(screen.getAllByRole('button', { name: 'Retry now' })).toHaveLength(2);   // the code email has none
    expect(screen.getByText('Ask for a new code')).toBeTruthy();

    fireEvent.click(screen.getAllByRole('button', { name: 'Retry now' })[0]);
    await waitFor(() => expect(calls).toContain('POST /api/admin/email-log/1/retry'));

    fireEvent.click(screen.getByRole('button', { name: /Retry all failed \(2\)/ }));
    await waitFor(() => expect(calls).toContain('POST /api/admin/email-log/retry-failed'));
    expect(await screen.findByText(/Retrying 2 failed email/)).toBeTruthy();
  });
});
