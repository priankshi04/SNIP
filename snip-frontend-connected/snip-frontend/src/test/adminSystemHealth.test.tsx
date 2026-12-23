/** System health page (screen Q8): rates, consumers, dead letters, depth chart and the queue table. */
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider } from '../context/AuthContext';
import { AdminSystemHealthPage } from '../pages/admin/AdminSystemHealthPage';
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
  user_id: 'a-1', full_name: 'Admin', email: 'admin@acme.in', tenant_id: 't-1',
  role: 'ADMIN', status: 'ACTIVE', is_email_verified: true,
};

const queue = (name: string, over: Record<string, unknown> = {}) => ({
  name, kind: 'work', ready: 0, unacked: 0, total: 0, consumers: 1, in_rate: 0, ack_rate: 0, dlq: 0,
  state: 'ok', reasons: [], ...over,
});

function mount(health: unknown) {
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith('/auth/me')) return Promise.resolve(json(admin));
      return Promise.resolve(json(health));
    })
  );
  render(
    <MemoryRouter initialEntries={['/admin/system-health']}>
      <AuthProvider>
        <Routes>
          <Route path="/admin/system-health" element={<AdminSystemHealthPage />} />
        </Routes>
      </AuthProvider>
    </MemoryRouter>
  );
}

describe('system health page', () => {
  beforeEach(() => {
    localStorage.clear();
    signIn();
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('shows the totals, the chart and a row per queue', async () => {
    mount({
      available: true, warnings: [], depth_queue: 'clicks.write',
      totals: { in_rate: 250, ack_rate: 248.5, consumers: 6, dead_letters: 0, backlog: 12 },
      depth_series: [{ t: 1000, ready: 2 }, { t: 1060, ready: 12 }, { t: 1120, ready: 5 }],
      queues: [
        queue('clicks.write', { ready: 12, in_rate: 250, ack_rate: 248.5 }),
        queue('email.send.retry.10s', { kind: 'retry', consumers: 0, dlq: null }),
        queue('clicks.write.dlq', { kind: 'dead-letter', consumers: 0, dlq: null }),
      ],
    });
    expect(await screen.findByText('clicks.write')).toBeTruthy();
    expect(screen.getAllByText('250.0').length).toBe(2);              // the tile and the queue's own row
    expect(screen.getAllByText('248.5').length).toBe(2);
    expect(screen.getByText('Consumers online')).toBeTruthy();
    expect(screen.getByRole('img', { name: /clicks.write queue depth/ })).toBeTruthy();
    expect(screen.getByText('email.send.retry.10s')).toBeTruthy();
    expect(screen.getAllByText('OK').length).toBe(3);
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('shows warnings, dead letters and the reason on the row', async () => {
    mount({
      available: true, depth_queue: 'clicks.write', depth_series: [],
      totals: { in_rate: 0, ack_rate: 0, consumers: 5, dead_letters: 2, backlog: 0 },
      warnings: [{ queue: 'reports.build.dlq', kind: 'dlq', message: '2 message(s) in reports.build.dlq: something failed for good.' }],
      queues: [
        queue('reports.build', { dlq: 2 }),
        queue('reports.build.dlq', { kind: 'dead-letter', total: 2, ready: 2, consumers: 0, dlq: null, state: 'warning', reasons: ['dead letters'] }),
      ],
    });
    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(screen.getByText(/1 warning/)).toBeTruthy();
    expect(screen.getByText(/something failed for good/)).toBeTruthy();
    expect(screen.getByText('Warning: dead letters')).toBeTruthy();
    expect(screen.getByText('Collecting samples...', { exact: false })).toBeTruthy();
  });

  it('says so when RabbitMQ cannot be reached', async () => {
    mount({ available: false, error: 'ConnectError: refused', totals: null, queues: [], warnings: [], depth_series: [], depth_queue: 'clicks.write' });
    expect(await screen.findByText(/RabbitMQ could not be reached/)).toBeTruthy();
    expect(screen.getByText(/ConnectError: refused/)).toBeTruthy();
    expect(screen.getByText(/Redirects are not affected/)).toBeTruthy();
  });
});
