import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Bell, CheckCheck, Lock } from 'lucide-react';
import { apiRequest, ApiError } from '../api/client';
import { useToast } from '../components/Toast';
import type { AppNotification, NotificationList, NotificationPreferences } from '../types/api';
import { formatDateTime } from '../utils/format';

type Tab = 'feed' | 'preferences';

export function NotificationsPage() {
  const { showToast } = useToast();
  const navigate = useNavigate();
  const [tab, setTab] = useState<Tab>('feed');
  const [data, setData] = useState<NotificationList | null>(null);
  const [prefs, setPrefs] = useState<NotificationPreferences | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadFeed = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await apiRequest<NotificationList>('/notifications?limit=50'));
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to load notifications.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadFeed();
  }, [loadFeed]);

  useEffect(() => {
    if (tab !== 'preferences' || prefs) return;
    (async () => {
      try {
        setPrefs(await apiRequest<NotificationPreferences>('/notifications/preferences'));
      } catch (err) {
        setError(err instanceof ApiError ? err.detail : 'Failed to load preferences.');
      }
    })();
  }, [tab, prefs]);

  async function open(n: AppNotification) {
    if (!n.read) {
      try {
        await apiRequest(`/notifications/${n.id}/read`, { method: 'POST' });
      } catch {
        // opening the link still works
      }
    }
    if (n.link) navigate(n.link);
    else loadFeed();
  }

  async function markAll() {
    try {
      await apiRequest('/notifications/mark-all-read', { method: 'POST' });
      showToast('All notifications marked as read.', 'success');
      await loadFeed();
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Could not mark them as read.', 'error');
    }
  }

  async function change(eventType: string, field: 'in_app' | 'email', value: boolean) {
    if (!prefs) return;
    const current = prefs.items.find((p) => p.event_type === eventType);
    if (!current) return;
    const next = { in_app: current.in_app, email: current.email, [field]: value };
    try {
      setPrefs(
        await apiRequest<NotificationPreferences>('/notifications/preferences', {
          method: 'PUT',
          body: { event_type: eventType, ...next },
        })
      );
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Could not save your choice.', 'error');
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Notifications</h1>
          <p className="mt-1 text-sm text-slate-500">What happened to your links and your company, and how you hear about it.</p>
        </div>
        {tab === 'feed' && (
          <button
            type="button"
            disabled={!data || data.unread === 0}
            onClick={markAll}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <CheckCheck className="h-3.5 w-3.5" /> Mark all as read
          </button>
        )}
      </div>

      <div className="flex gap-2" role="tablist">
        {(['feed', 'preferences'] as Tab[]).map((t) => (
          <button
            key={t}
            role="tab"
            aria-selected={tab === t}
            type="button"
            onClick={() => setTab(t)}
            className={`rounded-full px-3.5 py-1.5 text-xs font-semibold ${
              tab === t ? 'bg-slate-900 text-white' : 'bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-slate-50'
            }`}
          >
            {t === 'feed' ? `Feed${data && data.unread > 0 ? ` (${data.unread} unread)` : ''}` : 'Preferences'}
          </button>
        ))}
      </div>

      {error && <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</div>}

      {tab === 'feed' && (
        <div className="snip-card divide-y divide-slate-100 overflow-hidden">
          {loading ? (
            <div className="px-5 py-10 text-center text-slate-400">Loading notifications...</div>
          ) : !data || data.items.length === 0 ? (
            <div className="px-5 py-12 text-center text-slate-500">
              <Bell className="mx-auto mb-2 h-6 w-6 text-slate-300" />
              You're all caught up.
            </div>
          ) : (
            data.items.map((n) => (
              <button
                key={n.id}
                type="button"
                onClick={() => open(n)}
                className={`flex w-full items-start gap-3 px-5 py-4 text-left hover:bg-slate-50 ${n.read ? '' : 'bg-indigo-50/40'}`}
              >
                <span
                  aria-label={n.read ? 'Read' : 'Unread'}
                  className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${n.read ? 'bg-transparent' : 'bg-indigo-600'}`}
                />
                <span className="min-w-0 flex-1">
                  <span className={`block text-sm ${n.read ? 'text-slate-700' : 'font-semibold text-slate-900'}`}>{n.title}</span>
                  {n.body && <span className="mt-0.5 block text-xs text-slate-500">{n.body}</span>}
                </span>
                <span className="shrink-0 text-xs text-slate-400">{formatDateTime(n.created_at)}</span>
              </button>
            ))
          )}
        </div>
      )}

      {tab === 'preferences' && (
        <div className="snip-card overflow-hidden">
          <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
            <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wider text-slate-500">
              <tr>
                <th className="px-5 py-3.5">Tell me when</th>
                <th className="px-4 py-3.5 text-center">In Snip</th>
                <th className="px-4 py-3.5 text-center">By email</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {!prefs ? (
                <tr>
                  <td colSpan={3} className="px-5 py-10 text-center text-slate-400">
                    Loading preferences...
                  </td>
                </tr>
              ) : (
                <>
                  {prefs.items.map((p) => (
                    <tr key={p.event_type}>
                      <td className="px-5 py-3.5">
                        <div className="font-medium text-slate-900">{p.label}</div>
                        <div className="text-xs text-slate-500">{p.description}</div>
                      </td>
                      <td className="px-4 py-3.5 text-center">
                        <input
                          type="checkbox"
                          aria-label={`${p.label}: in Snip`}
                          checked={p.in_app}
                          onChange={(e) => change(p.event_type, 'in_app', e.target.checked)}
                          className="h-4 w-4 rounded border-slate-300 text-indigo-600"
                        />
                      </td>
                      <td className="px-4 py-3.5 text-center">
                        <input
                          type="checkbox"
                          aria-label={`${p.label}: by email`}
                          checked={p.email}
                          onChange={(e) => change(p.event_type, 'email', e.target.checked)}
                          className="h-4 w-4 rounded border-slate-300 text-indigo-600"
                        />
                      </td>
                    </tr>
                  ))}
                  {prefs.always_on.map((a) => (
                    <tr key={a.key} className="bg-slate-50/60">
                      <td className="px-5 py-3.5">
                        <div className="font-medium text-slate-700">{a.label}</div>
                        <div className="text-xs text-slate-500">{a.description}</div>
                      </td>
                      <td colSpan={2} className="px-4 py-3.5 text-center text-xs font-semibold text-slate-500">
                        <span className="inline-flex items-center gap-1">
                          <Lock className="h-3.5 w-3.5" /> Always on
                        </span>
                      </td>
                    </tr>
                  ))}
                </>
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
