import { useCallback, useEffect, useState } from 'react';
import { CalendarClock, Download, FileText, RefreshCw, Trash2 } from 'lucide-react';
import { apiRequest, ApiError, downloadAuthed } from '../api/client';
import { useToast } from '../components/Toast';
import type { ReportList, ReportRow, ReportScheduleRow, Workspace } from '../types/api';
import { formatDateTime } from '../utils/format';

const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const PRESETS = [
  { label: 'Last 7 days', days: 7 },
  { label: 'Last 30 days', days: 30 },
  { label: 'Last 90 days', days: 90 },
];

function isoDay(offsetDays: number): string {
  const d = new Date();
  d.setDate(d.getDate() + offsetDays);
  return d.toISOString().slice(0, 10);
}

function StatusBadge({ r }: { r: ReportRow }) {
  if (r.status === 'ready' && r.expired)
    return <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-600">Expired</span>;
  const styles: Record<string, string> = {
    queued: 'bg-amber-50 text-amber-700',
    running: 'bg-indigo-50 text-indigo-700',
    ready: 'bg-emerald-50 text-emerald-700',
    failed: 'bg-rose-50 text-rose-700',
  };
  const label = r.status === 'running' ? `Running ${r.progress}%` : r.status[0].toUpperCase() + r.status.slice(1);
  return <span className={`rounded-full px-2.5 py-1 text-xs font-semibold ${styles[r.status]}`}>{label}</span>;
}

export function ReportsPage() {
  const { showToast } = useToast();
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [reports, setReports] = useState<ReportRow[]>([]);
  const [schedules, setSchedules] = useState<ReportScheduleRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const [scope, setScope] = useState('');
  const [preset, setPreset] = useState('7');
  const [start, setStart] = useState(isoDay(-6));
  const [end, setEnd] = useState(isoDay(0));
  const [format, setFormat] = useState<'pdf' | 'csv'>('pdf');
  const [emailMe, setEmailMe] = useState(false);
  const [repeat, setRepeat] = useState(false);
  const [weekday, setWeekday] = useState(0);
  const [time, setTime] = useState('08:00');

  const load = useCallback(async () => {
    try {
      const [list, sched] = await Promise.all([
        apiRequest<ReportList>('/reports?limit=30'),
        apiRequest<ReportScheduleRow[]>('/reports/schedules'),
      ]);
      setReports(list.items);
      setSchedules(sched);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to load reports.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
    (async () => {
      try {
        setWorkspaces(await apiRequest<Workspace[]>('/workspaces'));
      } catch {
        /* the form still works for "everything I can see" */
      }
    })();
  }, [load]);

  // live status: poll while anything is still queued or running
  const busy = reports.some((r) => r.status === 'queued' || r.status === 'running');
  useEffect(() => {
    if (!busy) return;
    const t = setInterval(load, 2000);
    return () => clearInterval(t);
  }, [busy, load]);

  function pickPreset(value: string) {
    setPreset(value);
    if (value !== 'custom') {
      setStart(isoDay(-(Number(value) - 1)));
      setEnd(isoDay(0));
    }
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    try {
      await apiRequest('/reports', {
        method: 'POST',
        body: { workspace_id: scope || null, start_date: start, end_date: end, format, email_me: emailMe },
      });
      if (repeat) {
        const [hour, minute] = time.split(':').map(Number);
        await apiRequest('/reports/schedules', {
          method: 'POST',
          body: {
            workspace_id: scope || null, format, range_days: preset === 'custom' ? 7 : Number(preset),
            weekday, hour, minute, email_me: emailMe,
          },
        });
      }
      showToast('Report queued. You can leave this page; we will tell you when it is ready.', 'success');
      await load();
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Could not queue the report.', 'error');
    } finally {
      setSubmitting(false);
    }
  }

  async function tryAgain(r: ReportRow) {
    try {
      await apiRequest(`/reports/${r.id}/retry`, { method: 'POST' });
      showToast('A new request was queued.', 'success');
      await load();
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Could not try again.', 'error');
    }
  }

  async function download(r: ReportRow) {
    try {
      await downloadAuthed(`/reports/${r.id}/download`, r.file_name ?? `snip-report.${r.format}`);
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Download failed.', 'error');
      await load();
    }
  }

  async function removeSchedule(s: ReportScheduleRow) {
    try {
      await apiRequest(`/reports/schedules/${s.id}`, { method: 'DELETE' });
      await load();
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Could not remove the schedule.', 'error');
    }
  }

  const wsName = (id: string | null) => (id ? workspaces.find((w) => w.id === id)?.name ?? 'A workspace' : 'Everything I can see');

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">Reports</h1>
        <p className="mt-1 text-sm text-slate-500">
          Click reports are built in the background. Ask for one and leave; the file is kept for 7 days.
        </p>
      </div>

      {error && <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</div>}

      <form onSubmit={submit} className="snip-card space-y-4 p-5" aria-label="Request a report">
        <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
          <div>
            <label htmlFor="rp-scope" className="mb-1 block text-xs font-medium text-slate-600">Workspace</label>
            <select id="rp-scope" value={scope} onChange={(e) => setScope(e.target.value)} className="snip-input">
              <option value="">Everything I can see</option>
              {workspaces.map((w) => (
                <option key={w.id} value={w.id}>{w.name}</option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="rp-range" className="mb-1 block text-xs font-medium text-slate-600">Date range</label>
            <select id="rp-range" value={preset} onChange={(e) => pickPreset(e.target.value)} className="snip-input">
              {PRESETS.map((p) => (
                <option key={p.days} value={p.days}>{p.label}</option>
              ))}
              <option value="custom">Custom range</option>
            </select>
          </div>
          <div>
            <span className="mb-1 block text-xs font-medium text-slate-600">Format</span>
            <div className="flex gap-4 pt-2 text-sm text-slate-700">
              {(['pdf', 'csv'] as const).map((f) => (
                <label key={f} className="inline-flex items-center gap-1.5">
                  <input type="radio" name="rp-format" checked={format === f} onChange={() => setFormat(f)} />
                  {f.toUpperCase()}
                </label>
              ))}
            </div>
          </div>
        </div>

        {preset === 'custom' && (
          <div className="grid grid-cols-2 gap-4 md:w-2/3">
            <div>
              <label htmlFor="rp-start" className="mb-1 block text-xs font-medium text-slate-600">From</label>
              <input id="rp-start" type="date" value={start} max={end} onChange={(e) => setStart(e.target.value)} className="snip-input" />
            </div>
            <div>
              <label htmlFor="rp-end" className="mb-1 block text-xs font-medium text-slate-600">To</label>
              <input id="rp-end" type="date" value={end} min={start} onChange={(e) => setEnd(e.target.value)} className="snip-input" />
            </div>
          </div>
        )}

        <div className="flex flex-wrap items-center gap-x-6 gap-y-3 text-sm text-slate-700">
          <label className="inline-flex items-center gap-2">
            <input type="checkbox" checked={emailMe} onChange={(e) => setEmailMe(e.target.checked)} />
            Email me when it is ready
          </label>
          <label className="inline-flex items-center gap-2">
            <input type="checkbox" checked={repeat} onChange={(e) => setRepeat(e.target.checked)} />
            Repeat every
          </label>
          {repeat && (
            <span className="inline-flex items-center gap-2">
              <select aria-label="Weekday" value={weekday} onChange={(e) => setWeekday(Number(e.target.value))} className="snip-input w-auto">
                {WEEKDAYS.map((d, i) => (
                  <option key={d} value={i}>{d}</option>
                ))}
              </select>
              <input aria-label="Time (UTC)" type="time" value={time} onChange={(e) => setTime(e.target.value)} className="snip-input w-auto" />
              <span className="text-xs text-slate-500">UTC</span>
            </span>
          )}
        </div>

        <button type="submit" disabled={submitting} className="snip-btn-primary">
          <FileText className="h-4 w-4" />
          {submitting ? 'Queuing...' : 'Generate report'}
        </button>
      </form>

      {schedules.length > 0 && (
        <div className="snip-card divide-y divide-slate-100">
          <div className="flex items-center gap-2 px-5 py-3 text-sm font-semibold text-slate-900">
            <CalendarClock className="h-4 w-4 text-slate-400" /> Repeating reports
          </div>
          {schedules.map((s) => (
            <div key={s.id} className="flex items-center justify-between gap-3 px-5 py-3 text-sm text-slate-700">
              <span>
                Every {WEEKDAYS[s.weekday]} at {String(s.hour).padStart(2, '0')}:{String(s.minute).padStart(2, '0')} UTC ·{' '}
                {s.format.toUpperCase()} · last {s.range_days} days · {wsName(s.workspace_id)}
              </span>
              <button type="button" aria-label="Stop repeating" onClick={() => removeSchedule(s)} className="rounded p-1.5 text-slate-400 hover:bg-slate-100 hover:text-rose-600">
                <Trash2 className="h-4 w-4" />
              </button>
            </div>
          ))}
        </div>
      )}

      <div className="snip-card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
            <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wider text-slate-500">
              <tr>
                <th className="px-5 py-3.5">Requested</th>
                <th className="px-4 py-3.5">Report</th>
                <th className="px-4 py-3.5">Status</th>
                <th className="px-4 py-3.5 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {loading ? (
                <tr><td colSpan={4} className="px-5 py-10 text-center text-slate-400">Loading reports...</td></tr>
              ) : reports.length === 0 ? (
                <tr><td colSpan={4} className="px-5 py-10 text-center text-slate-500">No reports yet. Ask for one above.</td></tr>
              ) : (
                reports.map((r) => (
                  <tr key={r.id}>
                    <td className="px-5 py-3.5 text-slate-600">
                      {formatDateTime(r.created_at)}
                      {r.scheduled && <span className="ml-2 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-500">Repeating</span>}
                    </td>
                    <td className="px-4 py-3.5">
                      <div className="font-medium text-slate-900">
                        {r.kind === 'links_export' ? 'Links export' : `${r.range_start} to ${r.range_end}`} · {r.format.toUpperCase()}
                      </div>
                      <div className="text-xs text-slate-500">{wsName(r.workspace_id)}</div>
                      {r.status === 'running' && (
                        <div className="mt-1.5 h-1.5 w-40 overflow-hidden rounded-full bg-slate-100" role="progressbar" aria-valuenow={r.progress}>
                          <div className="h-full bg-indigo-600 transition-all" style={{ width: `${r.progress}%` }} />
                        </div>
                      )}
                      {r.status === 'queued' && r.error && <div className="mt-1 text-xs text-amber-700">Retrying after an error (attempt {r.attempt} of 4)</div>}
                      {r.status === 'failed' && <div className="mt-1 max-w-md truncate text-xs text-rose-600" title={r.error ?? ''}>{r.error}</div>}
                    </td>
                    <td className="px-4 py-3.5"><StatusBadge r={r} /></td>
                    <td className="px-4 py-3.5 text-right">
                      {r.download_url && (
                        <button type="button" onClick={() => download(r)} className="snip-btn-secondary px-3 py-1.5 text-xs">
                          <Download className="h-3.5 w-3.5" /> Download
                        </button>
                      )}
                      {r.status === 'failed' && (
                        <button type="button" onClick={() => tryAgain(r)} className="snip-btn-secondary px-3 py-1.5 text-xs">
                          <RefreshCw className="h-3.5 w-3.5" /> Try again
                        </button>
                      )}
                      {r.status === 'ready' && r.expired && <span className="text-xs text-slate-400">Request it again</span>}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
