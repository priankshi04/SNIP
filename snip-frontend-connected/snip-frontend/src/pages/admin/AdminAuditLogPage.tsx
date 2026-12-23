import { useCallback, useEffect, useState } from 'react';
import { ChevronLeft, ChevronRight, ClipboardList } from 'lucide-react';
import { apiRequest, ApiError } from '../../api/client';
import type {
  AdminUser,
  AdminUserListResponse,
  AuditLog,
  AuditLogListResponse,
} from '../../types/api';
import { formatDateTime } from '../../utils/format';

const PAGE_SIZE = 20;

const ACTION_OPTIONS = [
  '',
  'USER_INVITED',
  'INVITATION_EMAIL_VERIFIED',
  'INVITATION_ACCEPTED',
  'INVITATION_REGENERATED',
  'INVITATION_REVOKED',
  'USER_DISABLED',
  'USER_ENABLED',
  'USER_ROLE_CHANGED',
  'LINK_SHARED',
  'LINK_UPDATED',
  'LINK_DELETED',
  'PASSWORD_RESET_REQUESTED',
];

export function AdminAuditLogPage() {
  const [logs, setLogs] = useState<AuditLog[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [actionFilter, setActionFilter] = useState('');
  const [userLookup, setUserLookup] = useState<Record<string, AdminUser>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const res = await apiRequest<AdminUserListResponse>('/admin/users?limit=100');
        const map: Record<string, AdminUser> = {};
        for (const u of res.users) {
          map[u.id] = u;
        }
        setUserLookup(map);
      } catch {
        // Non-blocking lookup enhancement
      }
    })();
  }, []);

  const loadLogs = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams({
        limit: String(PAGE_SIZE),
        offset: String(offset),
      });
      if (actionFilter) params.set('action', actionFilter);
      const data = await apiRequest<AuditLogListResponse>(
        `/admin/audit-logs?${params.toString()}`
      );
      setLogs(data.logs);
      setTotal(data.total);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to load audit logs.');
    } finally {
      setLoading(false);
    }
  }, [offset, actionFilter]);

  useEffect(() => {
    loadLogs();
  }, [loadLogs]);

  function formatUserRef(id: string | null): string {
    if (!id) return 'System';
    const found = userLookup[id];
    return found ? `${found.full_name} (${found.email})` : id.slice(0, 8);
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">
            Audit log
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            Immutable security log of invitations, activations, role changes, and account status events.
          </p>
        </div>

        <select
          value={actionFilter}
          onChange={(e) => {
            setOffset(0);
            setActionFilter(e.target.value);
          }}
          className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 focus:border-indigo-600 focus:outline-none"
        >
          {ACTION_OPTIONS.map((act) => (
            <option key={act || 'ALL'} value={act}>
              {act || 'All actions'}
            </option>
          ))}
        </select>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          {error}
        </div>
      )}

      <div className="snip-card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
            <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wider text-slate-500">
              <tr>
                <th className="px-5 py-3.5">Time</th>
                <th className="px-4 py-3.5">Event</th>
                <th className="px-4 py-3.5">Actor</th>
                <th className="px-4 py-3.5">Target</th>
                <th className="px-5 py-3.5">Details</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {loading ? (
                <tr>
                  <td colSpan={5} className="px-5 py-10 text-center text-slate-400">
                    Loading audit events...
                  </td>
                </tr>
              ) : logs.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-5 py-10 text-center text-slate-500">
                    <ClipboardList className="mx-auto mb-2 h-6 w-6 text-slate-300" />
                    No audit log entries found.
                  </td>
                </tr>
              ) : (
                logs.map((log) => (
                  <tr key={log.id} className="align-top hover:bg-slate-50/70">
                    <td className="whitespace-nowrap px-5 py-3.5 text-xs text-slate-500">
                      {formatDateTime(log.created_at)}
                    </td>
                    <td className="px-4 py-3.5">
                      <span className="inline-flex rounded-md bg-slate-100 px-2 py-0.5 font-mono text-xs font-medium text-slate-800">
                        {log.action}
                      </span>
                    </td>
                    <td className="px-4 py-3.5 text-xs text-slate-700">
                      {formatUserRef(log.actor_user_id)}
                    </td>
                    <td className="px-4 py-3.5 text-xs text-slate-700">
                      {formatUserRef(log.target_user_id)}
                    </td>
                    <td className="px-5 py-3.5 font-mono text-xs text-slate-500">
                      {log.details ? JSON.stringify(log.details) : '—'}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {total > PAGE_SIZE && (
          <div className="flex items-center justify-between border-t border-slate-200 bg-slate-50 px-5 py-3 text-xs text-slate-600">
            <span>
              Showing {offset + 1}–{Math.min(offset + logs.length, total)} of {total}
            </span>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={offset === 0}
                onClick={() => setOffset((o) => Math.max(0, o - PAGE_SIZE))}
                className="inline-flex items-center gap-1 rounded-md border border-slate-300 bg-white px-2.5 py-1 font-medium disabled:opacity-40"
              >
                <ChevronLeft className="h-3.5 w-3.5" />
                Prev
              </button>
              <button
                type="button"
                disabled={offset + PAGE_SIZE >= total}
                onClick={() => setOffset((o) => o + PAGE_SIZE)}
                className="inline-flex items-center gap-1 rounded-md border border-slate-300 bg-white px-2.5 py-1 font-medium disabled:opacity-40"
              >
                Next
                <ChevronRight className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
