/** Reports page (screen Q5): request form, live job list, download / Try again, repeating reports. */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../components/Toast';
import { AuthProvider } from '../context/AuthContext';
import { ReportsPage } from '../pages/ReportsPage';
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
  user_id: 'u-1', full_name: 'Arun', email: 'arun@acme.in', tenant_id: 't-1',
  role: 'COORDINATOR', status: 'ACTIVE', is_email_verified: true,
};

const row = (id: string, over: Record<string, unknown> = {}) => ({
  id, kind: 'analytics', format: 'pdf', status: 'queued', progress: 0, workspace_id: null,
  range_start: '2026-12-14', range_end: '2026-12-20', email_me: false, file_name: null, file_size: null,
  error: null, attempt: 0, created_at: '2026-12-21T08:00:00Z', finished_at: null, expires_at: null,
  expired: false, download_url: null, scheduled: false, ...over,
});

function mount() {
  render(
    <MemoryRouter initialEntries={['/reports']}>
      <ToastProvider>
        <AuthProvider>
          <Routes>
            <Route path="/reports" element={<ReportsPage />} />
          </Routes>
        </AuthProvider>
      </ToastProvider>
    </MemoryRouter>
  );
}

function stub(reports: unknown[], schedules: unknown[] = [], calls: { method: string; url: string; body?: unknown }[] = []) {
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input).replace('/api', '');
      const method = init?.method ?? 'GET';
      calls.push({ method, url, body: init?.body ? JSON.parse(String(init.body)) : undefined });
      if (url.endsWith('/auth/me')) return Promise.resolve(json(me));
      if (url.startsWith('/workspaces')) return Promise.resolve(json([{ id: 'w-1', name: 'Diwali' }]));
      if (url.startsWith('/reports/schedules') && method === 'GET') return Promise.resolve(json(schedules));
      if (url.startsWith('/reports/schedules')) return Promise.resolve(json({}, method === 'DELETE' ? 204 : 201));
      if (url.startsWith('/reports?')) return Promise.resolve(json({ total: reports.length, limit: 30, offset: 0, items: reports }));
      if (url.endsWith('/retry')) return Promise.resolve(json({ id: 'r-new', status: 'queued' }, 202));
      if (url === '/reports' && method === 'POST') return Promise.resolve(json({ id: 'r-new', status: 'queued' }, 202));
      return Promise.resolve(json({}));
    })
  );
  return calls;
}

describe('reports page', () => {
  beforeEach(() => {
    localStorage.clear();
    signIn();
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('shows queued, running with progress, ready and failed jobs with the right actions', async () => {
    stub([
      row('r-1', { status: 'queued' }),
      row('r-2', { status: 'running', progress: 45 }),
      row('r-3', { status: 'ready', progress: 100, file_name: 'snip-report.pdf', download_url: '/reports/r-3/download' }),
      row('r-4', { status: 'failed', error: 'RuntimeError: boom', attempt: 4 }),
      row('r-5', { status: 'ready', expired: true, file_name: 'old.pdf' }),
    ]);
    mount();
    expect(await screen.findByText('Queued')).toBeTruthy();
    expect(screen.getByText('Running 45%')).toBeTruthy();
    expect(screen.getByRole('progressbar').getAttribute('aria-valuenow')).toBe('45');
    expect(screen.getAllByRole('button', { name: /Download/ })).toHaveLength(1);
    expect(screen.getByRole('button', { name: /Try again/ })).toBeTruthy();
    expect(screen.getByText('Failed')).toBeTruthy();
    expect(screen.getByText('RuntimeError: boom')).toBeTruthy();
    expect(screen.getByText('Expired')).toBeTruthy();
    expect(screen.getByText('Request it again')).toBeTruthy();
  });

  it('requests a report with the chosen workspace, range and format', async () => {
    const calls = stub([]);
    mount();
    expect(await screen.findByText(/No reports yet/)).toBeTruthy();
    fireEvent.change(await screen.findByLabelText('Workspace'), { target: { value: 'w-1' } });
    fireEvent.click(screen.getByLabelText('CSV'));
    fireEvent.click(screen.getByLabelText('Email me when it is ready'));
    fireEvent.click(screen.getByRole('button', { name: /Generate report/ }));
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.url === '/reports')).toBe(true));
    const post = calls.find((c) => c.method === 'POST' && c.url === '/reports')!;
    expect(post.body).toMatchObject({ workspace_id: 'w-1', format: 'csv', email_me: true });
    expect((post.body as { start_date: string }).start_date).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(await screen.findByText(/Report queued/)).toBeTruthy();
  });

  it('"Repeat every" also creates a schedule', async () => {
    const calls = stub([]);
    mount();
    fireEvent.click(await screen.findByLabelText('Repeat every'));
    fireEvent.change(screen.getByLabelText('Weekday'), { target: { value: '0' } });
    fireEvent.change(screen.getByLabelText('Time (UTC)'), { target: { value: '08:00' } });
    fireEvent.click(screen.getByRole('button', { name: /Generate report/ }));
    await waitFor(() => expect(calls.some((c) => c.url === '/reports/schedules' && c.method === 'POST')).toBe(true));
    expect(calls.find((c) => c.url === '/reports/schedules' && c.method === 'POST')!.body).toMatchObject({
      weekday: 0, hour: 8, minute: 0, range_days: 7, format: 'pdf',
    });
  });

  it('Try again sends a new request, and a repeating report can be stopped', async () => {
    const calls = stub(
      [row('r-4', { status: 'failed', error: 'boom' })],
      [{ id: 's-1', workspace_id: null, format: 'pdf', range_days: 7, weekday: 0, hour: 8, minute: 0, email_me: false, last_run_on: null }]
    );
    mount();
    expect(await screen.findByText(/Every Monday at 08:00 UTC/)).toBeTruthy();
    fireEvent.click(await screen.findByRole('button', { name: /Try again/ }));
    await waitFor(() => expect(calls.some((c) => c.url === '/reports/r-4/retry' && c.method === 'POST')).toBe(true));
    fireEvent.click(screen.getByRole('button', { name: 'Stop repeating' }));
    await waitFor(() => expect(calls.some((c) => c.url === '/reports/schedules/s-1' && c.method === 'DELETE')).toBe(true));
  });
});
