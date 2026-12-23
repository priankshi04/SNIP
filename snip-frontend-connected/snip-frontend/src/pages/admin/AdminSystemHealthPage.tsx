import { useCallback, useEffect, useState } from 'react';
import { Activity, AlertTriangle, CheckCircle2, Skull, Users } from 'lucide-react';
import { apiRequest, ApiError } from '../../api/client';
import type { HealthQueue, SystemHealth } from '../../types/api';

const REFRESH_MS = 5000;

function Tile({ label, value, tone = 'default', icon }: { label: string; value: string; tone?: 'default' | 'warn'; icon: React.ReactNode }) {
  return (
    <div className={`snip-card p-4 ${tone === 'warn' ? 'border-rose-200 bg-rose-50' : ''}`}>
      <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-500">
        {icon}
        {label}
      </div>
      <div className={`mt-2 text-2xl font-bold ${tone === 'warn' ? 'text-rose-700' : 'text-slate-900'}`}>{value}</div>
    </div>
  );
}

/** A small line chart of queue depth (no chart library: an inline SVG is enough for one series). */
function DepthChart({ series, queue }: { series: { t: number; ready: number }[]; queue: string }) {
  if (series.length < 2) {
    return <div className="py-10 text-center text-sm text-slate-400">Collecting samples... the chart fills in as the monitor runs.</div>;
  }
  const W = 640;
  const H = 150;
  const pad = 28;
  const t0 = series[0].t;
  const t1 = series[series.length - 1].t;
  const max = Math.max(1, ...series.map((s) => s.ready));
  const x = (t: number) => pad + ((t - t0) / Math.max(1, t1 - t0)) * (W - pad * 1.5);
  const y = (v: number) => H - pad - (v / max) * (H - pad * 1.6);
  const points = series.map((s) => `${x(s.t).toFixed(1)},${y(s.ready).toFixed(1)}`).join(' ');
  const minutes = Math.round((t1 - t0) / 60);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={`${queue} queue depth over the last ${minutes} minutes`}>
      <line x1={pad} y1={H - pad} x2={W - 6} y2={H - pad} stroke="#e2e8f0" />
      <line x1={pad} y1={y(max)} x2={W - 6} y2={y(max)} stroke="#f1f5f9" />
      <text x={4} y={y(max) + 4} fontSize="10" fill="#94a3b8">{max}</text>
      <text x={4} y={H - pad + 4} fontSize="10" fill="#94a3b8">0</text>
      <polyline points={points} fill="none" stroke="#4f46e5" strokeWidth="2" />
      <text x={pad} y={H - 8} fontSize="10" fill="#94a3b8">{minutes} min ago</text>
      <text x={W - 36} y={H - 8} fontSize="10" fill="#94a3b8">now</text>
    </svg>
  );
}

function StateBadge({ q }: { q: HealthQueue }) {
  if (q.state === 'ok') return <span className="rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-700">OK</span>;
  return (
    <span className="rounded-full bg-rose-50 px-2.5 py-1 text-xs font-semibold text-rose-700" title={q.reasons.join(', ')}>
      Warning: {q.reasons.join(', ')}
    </span>
  );
}

export function AdminSystemHealthPage() {
  const [data, setData] = useState<SystemHealth | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await apiRequest<SystemHealth>('/admin/system-health'));
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to load system health.');
    }
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(load, REFRESH_MS);
    return () => clearInterval(t);
  }, [load]);

  const totals = data?.totals;
  const kindLabel: Record<string, string> = { work: 'Work', retry: 'Retry wait', 'dead-letter': 'Dead letters', other: 'Other' };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">System health</h1>
        <p className="mt-1 text-sm text-slate-500">
          What the background workers are doing. Refreshes every few seconds. Short links keep working even if everything here is red.
        </p>
      </div>

      {error && <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</div>}

      {data && !data.available && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900" role="alert">
          RabbitMQ could not be reached, so there is nothing to show. Redirects are not affected; clicks and emails wait until it is back.
          {data.error && <div className="mt-1 text-xs text-amber-700">{data.error}</div>}
        </div>
      )}

      {data?.warnings && data.warnings.length > 0 && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800" role="alert">
          <div className="flex items-center gap-2 font-semibold">
            <AlertTriangle className="h-4 w-4" /> {data.warnings.length} warning{data.warnings.length > 1 ? 's' : ''}
          </div>
          <ul className="mt-1 list-disc pl-6">
            {data.warnings.map((w) => (
              <li key={`${w.kind}-${w.queue}`}>{w.message}</li>
            ))}
          </ul>
        </div>
      )}

      {totals && (
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          <Tile label="Messages in / s" value={totals.in_rate.toFixed(1)} icon={<Activity className="h-4 w-4" />} />
          <Tile label="Acked / s" value={totals.ack_rate.toFixed(1)} icon={<CheckCircle2 className="h-4 w-4" />} />
          <Tile label="Consumers online" value={String(totals.consumers)} icon={<Users className="h-4 w-4" />} />
          <Tile
            label="Dead letters"
            value={String(totals.dead_letters)}
            tone={totals.dead_letters > 0 ? 'warn' : 'default'}
            icon={<Skull className="h-4 w-4" />}
          />
        </div>
      )}

      {data?.available && (
        <div className="snip-card p-5">
          <div className="mb-2 flex items-baseline justify-between">
            <h2 className="text-sm font-semibold text-slate-900">Queue depth: {data.depth_queue}</h2>
            <span className="text-xs text-slate-500">{totals?.backlog ?? 0} waiting across all work queues</span>
          </div>
          <DepthChart series={data.depth_series} queue={data.depth_queue} />
        </div>
      )}

      {data?.available && (
        <div className="snip-card overflow-hidden">
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
              <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-5 py-3.5">Queue</th>
                  <th className="px-3 py-3.5 text-right">Ready</th>
                  <th className="px-3 py-3.5 text-right">Unacked</th>
                  <th className="px-3 py-3.5 text-right">Consumers</th>
                  <th className="px-3 py-3.5 text-right">In / s</th>
                  <th className="px-3 py-3.5 text-right">Ack / s</th>
                  <th className="px-3 py-3.5 text-right">DLQ</th>
                  <th className="px-4 py-3.5">State</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {data.queues.map((q) => (
                  <tr key={q.name} className={q.kind === 'work' ? '' : 'text-slate-500'}>
                    <td className="px-5 py-3">
                      <div className="font-medium text-slate-900">{q.name}</div>
                      <div className="text-[11px] text-slate-400">{kindLabel[q.kind]}</div>
                    </td>
                    <td className="px-3 py-3 text-right tabular-nums">{q.ready}</td>
                    <td className="px-3 py-3 text-right tabular-nums">{q.unacked}</td>
                    <td className="px-3 py-3 text-right tabular-nums">{q.consumers}</td>
                    <td className="px-3 py-3 text-right tabular-nums">{q.in_rate.toFixed(1)}</td>
                    <td className="px-3 py-3 text-right tabular-nums">{q.ack_rate.toFixed(1)}</td>
                    <td className={`px-3 py-3 text-right tabular-nums ${q.dlq ? 'font-semibold text-rose-700' : ''}`}>{q.dlq ?? ''}</td>
                    <td className="px-4 py-3"><StateBadge q={q} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {!data && !error && <div className="py-10 text-center text-slate-400">Loading system health...</div>}
    </div>
  );
}
