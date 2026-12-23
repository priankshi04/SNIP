import { useCallback, useEffect, useState } from 'react';
import { ChevronLeft, ChevronRight, Mail, RefreshCw } from 'lucide-react';
import { apiRequest, ApiError } from '../../api/client';
import { useToast } from '../../components/Toast';
import type { EmailLogItem, EmailLogResponse } from '../../types/api';
import { formatDateTime } from '../../utils/format';

const PAGE_SIZE = 20;

const STATUS_TABS: { value: string; label: string }[] = [
  { value: '', label: 'All' },
  { value: 'failed', label: 'Failed' },
  { value: 'retrying', label: 'Retrying' },
  { value: 'sent', label: 'Sent' },
];

const TEMPLATE_LABELS: Record<string, string> = {
  invite: 'Invitation',
  workspace_invitation: 'Workspace invitation',
  otp: 'Sign-in / verification code',
  magic_link: 'Secure link',
  verification_link: 'Email verification',
};

function StatusPill({ status }: { status: EmailLogItem['status'] }) {
  const styles: Record<string, string> = {
    sent: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
    retrying: 'bg-amber-50 text-amber-700 ring-amber-200',
    failed: 'bg-rose-50 text-rose-700 ring-rose-200',
    queued: 'bg-slate-100 text-slate-600 ring-slate-200',
  };
  const label = status.charAt(0).toUpperCase() + status.slice(1);
  return (
    <span className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${styles[status]}`}>
      {label}
    </span>
  );
}

export function AdminEmailLogPage() {
  const { showToast } = useToast();
  const [items, setItems] = useState<EmailLogItem[]>([]);
  const [total, setTotal] = useState(0);
  const [failed, setFailed] = useState(0);
  const [offset, setOffset] = useState(0);
  const [status, setStatus] = useState('');
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<number | 'all' | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) });
      if (status) params.set('status', status);
      const data = await apiRequest<EmailLogResponse>(`/admin/email-log?${params.toString()}`);
      setItems(data.items);
      setTotal(data.total);
      setFailed(data.failed);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to load the email log.');
    } finally {
      setLoading(false);
    }
  }, [offset, status]);

  useEffect(() => {
    load();
  }, [load]);

  async function retryOne(item: EmailLogItem) {
    setBusy(item.id);
    try {
      await apiRequest(`/admin/email-log/${item.id}/retry`, { method: 'POST' });
      showToast(`Retrying the email to ${item.to}.`, 'success');
      await load();
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Could not retry this email.', 'error');
    } finally {
      setBusy(null);
    }
  }

  async function retryAll() {
    setBusy('all');
    try {
      const res = await apiRequest<{ retried: number; skipped: number }>('/admin/email-log/retry-failed', {
        method: 'POST',
      });
      const skipped = res.skipped ? ` ${res.skipped} sign-in code or reset email(s) were skipped; ask those users for a new one.` : '';
      showToast(`Retrying ${res.retried} failed email(s).${skipped}`, 'success');
      await load();
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Could not retry the failed emails.', 'error');
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Email log</h1>
          <p className="mt-1 text-sm text-slate-500">
            Every email Snip sends for your company: attempts, the last response from the mail server, and retries.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => load()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Refresh
          </button>
          <button
            type="button"
            disabled={failed === 0 || busy === 'all'}
            onClick={retryAll}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50"
          >
            Retry all failed{failed > 0 ? ` (${failed})` : ''}
          </button>
        </div>
      </div>

      <div className="flex flex-wrap gap-2" role="tablist" aria-label="Filter by status">
        {STATUS_TABS.map((tab) => (
          <button
            key={tab.value || 'all'}
            role="tab"
            aria-selected={status === tab.value}
            type="button"
            onClick={() => {
              setOffset(0);
              setStatus(tab.value);
            }}
            className={`rounded-full px-3.5 py-1.5 text-xs font-semibold ${
              status === tab.value ? 'bg-slate-900 text-white' : 'bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-slate-50'
            }`}
          >
            {tab.label}
            {tab.value === 'failed' && failed > 0 ? ` (${failed})` : ''}
          </button>
        ))}
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</div>
      )}

      <div className="snip-card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
            <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wider text-slate-500">
              <tr>
                <th className="px-5 py-3.5">Email</th>
                <th className="px-4 py-3.5">Attempt</th>
                <th className="px-4 py-3.5">Last response</th>
                <th className="px-4 py-3.5">Next try</th>
                <th className="px-4 py-3.5">Status</th>
                <th className="px-5 py-3.5 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {loading ? (
                <tr>
                  <td colSpan={6} className="px-5 py-10 text-center text-slate-400">
                    Loading emails...
                  </td>
                </tr>
              ) : items.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-5 py-10 text-center text-slate-500">
                    <Mail className="mx-auto mb-2 h-6 w-6 text-slate-300" />
                    No emails here yet.
                  </td>
                </tr>
              ) : (
                items.map((item) => (
                  <tr key={item.id} className="align-top hover:bg-slate-50/70">
                    <td className="px-5 py-3.5">
                      <div className="font-medium text-slate-900">{item.to}</div>
                      <div className="text-xs text-slate-500">
                        {TEMPLATE_LABELS[item.template] ?? item.template} · {formatDateTime(item.created_at)}
                        {item.priority >= 9 && (
                          <span className="ml-1.5 rounded bg-indigo-50 px-1.5 py-0.5 font-semibold text-indigo-700">
                            priority
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="whitespace-nowrap px-4 py-3.5 text-slate-700">
                      {item.attempt} / {item.max_attempts}
                    </td>
                    <td className="max-w-xs px-4 py-3.5 font-mono text-xs text-slate-600 break-words">
                      {item.last_response ?? '—'}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3.5 text-xs text-slate-500">
                      {item.status === 'retrying' ? formatDateTime(item.next_try_at) : '—'}
                    </td>
                    <td className="px-4 py-3.5">
                      <StatusPill status={item.status} />
                    </td>
                    <td className="px-5 py-3.5 text-right">
                      {item.status === 'failed' &&
                        (item.retryable ? (
                          <button
                            type="button"
                            disabled={busy === item.id}
                            onClick={() => retryOne(item)}
                            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                          >
                            Retry now
                          </button>
                        ) : (
                          <span className="text-xs text-slate-400">Ask for a new code</span>
                        ))}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        <div className="flex items-center justify-between border-t border-slate-100 px-5 py-3 text-xs text-slate-500">
          <span>
            {total === 0 ? 'No emails' : `${offset + 1}–${Math.min(offset + PAGE_SIZE, total)} of ${total}`}
          </span>
          <div className="flex gap-1">
            <button
              type="button"
              aria-label="Previous page"
              disabled={offset === 0}
              onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
              className="rounded-md border border-slate-200 p-1.5 disabled:opacity-40"
            >
              <ChevronLeft className="h-4 w-4" />
            </button>
            <button
              type="button"
              aria-label="Next page"
              disabled={offset + PAGE_SIZE >= total}
              onClick={() => setOffset(offset + PAGE_SIZE)}
              className="rounded-md border border-slate-200 p-1.5 disabled:opacity-40"
            >
              <ChevronRight className="h-4 w-4" />
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
