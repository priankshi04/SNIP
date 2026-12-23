import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  ArrowLeft,
  Copy,
  Download,
  ExternalLink,
  Info,
  Pencil,
  Play,
  Plus,
  QrCode,
  Share2,
  Trash2,
  UserCog,
  CheckCircle2,
  XCircle,
} from 'lucide-react';
import { apiRequest, ApiError, downloadAuthed, fetchQrBlobUrl } from '../../api/client';
import { Modal } from '../../components/Modal';
import { ChangeOwnerModal } from '../../components/CoordinatorTools';
import { EditLinkModal, ShareLinkModal } from '../../components/LinkModals';
import { useToast } from '../../components/Toast';
import { useAuth } from '../../context/AuthContext';
import type { ActivityItem, LinkShareDetail, LinkStats, RedirectTrace, SnipLink, Workspace } from '../../types/api';
import {
  buildShortUrl,
  describeActivity,
  displayShortPath,
  formatDateTime,
  formatShortDate,
} from '../../utils/format';

export function LinkDetailPage() {
  const { linkId } = useParams();
  const { user } = useAuth();
  const { showToast } = useToast();

  const [link, setLink] = useState<SnipLink | null>(null);
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [qrUrl, setQrUrl] = useState<string | null>(null);
  const [shares, setShares] = useState<LinkShareDetail[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [editOpen, setEditOpen] = useState(false);
  const [shareOpen, setShareOpen] = useState(false);
  const [stats, setStats] = useState<LinkStats | null>(null);
  const [trace, setTrace] = useState<RedirectTrace | null>(null);
  const [tracing, setTracing] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [ownerOpen, setOwnerOpen] = useState(false);
  const [activity, setActivity] = useState<ActivityItem[]>([]);
  const [deleting, setDeleting] = useState(false);
  const navigate = useNavigate();

  const loadDetail = useCallback(async () => {
    if (!linkId) return;
    setLoading(true);
    setError(null);
    try {
      const data = await apiRequest<SnipLink>(`/links/${linkId}`);
      setLink(data);
      try {
        const wsList = await apiRequest<Workspace[]>('/workspaces');
        setWorkspace(wsList.find((w) => w.id === data.workspace_id) || null);
      } catch {
        // non-blocking
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Unable to load link.');
    } finally {
      setLoading(false);
    }
  }, [linkId]);

  useEffect(() => {
    loadDetail();
  }, [loadDetail]);

  const loadShares = useCallback(async () => {
    if (!linkId) return;
    try {
      setShares(await apiRequest<LinkShareDetail[]>(`/links/${linkId}/shares`));
    } catch {
      setShares([]);
    }
  }, [linkId]);

  useEffect(() => {
    if (!link) return;
    let objectUrl: string | null = null;
    let cancelled = false;
    fetchQrBlobUrl(link.id)
      .then((u) => {
        if (cancelled) {
          URL.revokeObjectURL(u);
          return;
        }
        objectUrl = u;
        setQrUrl(u);
      })
      .catch(() => {
        // keep the page usable if the image cannot be generated
      });
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [link]);

  useEffect(() => {
    if (!linkId) return;
    apiRequest<LinkStats>(`/links/${linkId}/stats?days=30`)
      .then(setStats)
      .catch(() => setStats(null));
  }, [linkId]);

  async function runTrace() {
    if (!link) return;
    setTracing(true);
    try {
      setTrace(await apiRequest<RedirectTrace>(`/links/${link.id}/test-redirect`, { method: 'POST' }));
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Could not run the redirect test.', 'error');
    } finally {
      setTracing(false);
    }
  }

  async function exportCsv() {
    if (!link) return;
    try {
      await downloadAuthed(`/links/${link.id}/clicks.csv`, `snip-${link.short_code}-clicks.csv`);
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Could not export clicks.', 'error');
    }
  }

  async function confirmDelete() {
    if (!link) return;
    setDeleting(true);
    try {
      await apiRequest(`/links/${link.id}`, { method: 'DELETE' });
      showToast('Moved to Trash. You can restore it for 30 days.', 'success');
      navigate(`/workspaces/${link.workspace_id}/links`);
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Unable to delete link.', 'error');
      setDeleting(false);
    }
  }

  const canManage =
    link &&
    ((user?.role === 'COORDINATOR' &&
      (!workspace || workspace.created_by === user.user_id)) ||
      (user?.role === 'MEMBER' && link.created_by === user.user_id));

  const loadActivity = useCallback(async () => {
    if (!linkId) return;
    try {
      setActivity(await apiRequest<ActivityItem[]>(`/links/${linkId}/activity`));
    } catch {
      setActivity([]);
    }
  }, [linkId]);

  useEffect(() => {
    if (canManage) {
      loadShares();
      loadActivity();
    }
  }, [canManage, loadShares, loadActivity]);

  const isWorkspaceCoordinator =
    user?.role === 'COORDINATOR' && (!workspace || workspace.created_by === user.user_id);

  async function handleRevokeShare(recipientUserId: string) {
    if (!link) return;
    try {
      await apiRequest(`/links/${link.id}/shares/${recipientUserId}`, {
        method: 'DELETE',
      });
      setShares((prev) => prev.filter((s) => s.user_id !== recipientUserId));
      showToast('Share access removed.', 'success');
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Failed to remove share.', 'error');
    }
  }

  if (loading) {
    return (
      <div className="snip-card p-8 text-center text-sm text-slate-500">
        Loading link details...
      </div>
    );
  }

  if (error || !link) {
    return (
      <div className="space-y-4">
        <Link
          to="/links"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-600 hover:text-slate-900"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to links
        </Link>
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-5 py-4 text-sm text-rose-800">
          {error || 'Link not found.'}
        </div>
      </div>
    );
  }

  const shortUrl = buildShortUrl(link.short_code);

  return (
    <div className="space-y-6">
      <div>
        <Link
          to={`/workspaces/${link.workspace_id}/links`}
          className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-600 hover:text-slate-900"
        >
          <ArrowLeft className="h-4 w-4" />
          {workspace ? `${workspace.name} · Links` : 'Links'}
        </Link>

        <div className="mt-3 flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2.5">
              <h1 className="font-mono text-2xl font-bold text-indigo-600">
                {displayShortPath(link.short_code)}
              </h1>
              <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-600">
                {link.is_custom_alias ? 'Custom alias' : 'Auto-generated'}
              </span>
            </div>
            {link.title && (
              <p className="mt-1 text-base font-medium text-slate-800">{link.title}</p>
            )}
            <p className="mt-1 break-all text-sm text-slate-600">
              → {link.destination_url}
            </p>
            {(link.tags ?? []).length > 0 && (
              <div className="mt-2 flex flex-wrap gap-1">
                {(link.tags ?? []).map((t) => (
                  <span key={t} className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-600">
                    #{t}
                  </span>
                ))}
              </div>
            )}
          </div>

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => {
                navigator.clipboard?.writeText(shortUrl);
                showToast('Short URL copied.', 'success');
              }}
              className="snip-btn-secondary"
            >
              <Copy className="h-4 w-4" />
              Copy link
            </button>
            <a
              href={`${shortUrl}+`}
              target="_blank"
              rel="noreferrer"
              className="snip-btn-secondary"
            >
              <ExternalLink className="h-4 w-4" />
              Preview (+)
            </a>
            <button type="button" onClick={exportCsv} className="snip-btn-secondary">
              <Download className="h-4 w-4" />
              Export CSV
            </button>
            <button
              type="button"
              onClick={runTrace}
              disabled={tracing}
              className="snip-btn-secondary"
            >
              <Play className="h-4 w-4" />
              {tracing ? 'Testing...' : 'Test the redirect'}
            </button>
            {canManage && (
              <>
                <button
                  type="button"
                  onClick={() => setDeleteOpen(true)}
                  className="snip-btn-secondary text-rose-700"
                >
                  <Trash2 className="h-4 w-4" />
                  Delete
                </button>
                {isWorkspaceCoordinator && (
                  <button
                    type="button"
                    onClick={() => setOwnerOpen(true)}
                    className="snip-btn-secondary"
                  >
                    <UserCog className="h-4 w-4" />
                    Change owner
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => setShareOpen(true)}
                  className="snip-btn-secondary"
                >
                  <Share2 className="h-4 w-4" />
                  Share
                </button>
                <button
                  type="button"
                  onClick={() => setEditOpen(true)}
                  className="snip-btn-primary"
                >
                  <Pencil className="h-4 w-4" />
                  Edit link
                </button>
              </>
            )}
          </div>
        </div>
      </div>

      {/* Role notice banner matching PDF p11 / p15 */}
      {!canManage && (
        <div className="flex items-start gap-2.5 rounded-xl border border-slate-200 bg-slate-100/70 px-4 py-3 text-xs text-slate-700">
          <Info className="mt-0.5 h-4 w-4 shrink-0 text-slate-500" />
          <span>
            You have read-only access to this link. Only its creator or workspace Coordinator can edit the destination or manage individual Viewer shares.
          </span>
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        {/* Metadata + Who can see this link */}
        <div className="space-y-6 lg:col-span-2">
          {trace && (
            <div className="snip-card p-6" role="region" aria-label="Redirect test">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold text-slate-900">Redirect test</h2>
                <span className="text-xs text-slate-500">Test runs are not counted as clicks</span>
              </div>
              <ol className="mt-3 space-y-2">
                {trace.steps.map((step) => (
                  <li key={step.name} className="flex items-start gap-2 text-sm">
                    {step.ok ? (
                      <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
                    ) : (
                      <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                    )}
                    <div>
                      <span className="font-medium text-slate-800">{step.name}</span>
                      <span className="block break-all text-xs text-slate-600">{step.detail}</span>
                    </div>
                  </li>
                ))}
              </ol>
            </div>
          )}

          <div className="snip-card p-6">
            <h2 className="text-sm font-semibold text-slate-900">Clicks · last 30 days</h2>
            {stats ? (
              <>
                <dl className="mt-3 grid grid-cols-3 gap-4 text-sm">
                  <div>
                    <dt className="text-xs text-slate-500">All time</dt>
                    <dd className="text-xl font-semibold tabular-nums text-slate-900">
                      {stats.total_clicks.toLocaleString()}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-slate-500">Last 30 days</dt>
                    <dd className="text-xl font-semibold tabular-nums text-slate-900">
                      {stats.clicks_in_range.toLocaleString()}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-slate-500">Unique visitors</dt>
                    <dd className="text-xl font-semibold tabular-nums text-slate-900">
                      {stats.unique_visitors.toLocaleString()}
                    </dd>
                  </div>
                </dl>
                <div
                  className="mt-4 flex h-24 items-end gap-0.5"
                  role="img"
                  aria-label={`Clicks per day for the last ${stats.days} days`}
                >
                  {stats.by_day.map((d) => {
                    const max = Math.max(1, ...stats.by_day.map((x) => x.clicks));
                    return (
                      <div
                        key={d.date}
                        title={`${d.date}: ${d.clicks}`}
                        className="flex-1 rounded-t bg-indigo-500/80"
                        style={{ height: `${Math.max(d.clicks ? 6 : 2, (d.clicks / max) * 100)}%`, opacity: d.clicks ? 1 : 0.25 }}
                      />
                    );
                  })}
                </div>
                <div className="mt-5 grid grid-cols-1 gap-5 sm:grid-cols-2">
                  {[
                    ['Top referrers', stats.top_referrers],
                    ['Devices', stats.devices],
                  ].map(([label, rows]) => (
                    <div key={label as string}>
                      <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                        {label as string}
                      </div>
                      {(rows as LinkStats['devices']).length === 0 ? (
                        <p className="mt-1 text-xs text-slate-500">No clicks yet.</p>
                      ) : (
                        <ul className="mt-1 space-y-1 text-sm">
                          {(rows as LinkStats['devices']).map((r) => (
                            <li key={r.name} className="flex justify-between gap-3">
                              <span className="truncate text-slate-700">{r.name}</span>
                              <span className="tabular-nums text-slate-500">{r.clicks}</span>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  ))}
                </div>
                <p className="mt-4 text-[11px] text-slate-400">
                  Bots and link-preview crawlers are not counted. Countries are not shown because
                  Snip stores only a hashed IP address.
                </p>
              </>
            ) : (
              <p className="mt-2 text-xs text-slate-500">Click statistics are not available.</p>
            )}
          </div>

          <div className="snip-card p-6">
            <h2 className="text-sm font-semibold text-slate-900">Link details</h2>
            <dl className="mt-4 grid grid-cols-1 gap-4 text-sm sm:grid-cols-2">
              <div>
                <dt className="text-xs text-slate-500">Owner</dt>
                <dd className="mt-0.5 text-sm font-medium text-slate-800">
                  {link.created_by === user?.user_id
                    ? 'You'
                    : link.owner_name || 'Former teammate'}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Workspace</dt>
                <dd className="mt-0.5 text-sm text-slate-800">
                  {workspace?.name || '—'}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Created</dt>
                <dd className="mt-0.5 text-xs text-slate-800">
                  {formatDateTime(link.created_at)}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Last updated</dt>
                <dd className="mt-0.5 text-xs text-slate-800">
                  {formatDateTime(link.updated_at)}
                </dd>
              </div>
            </dl>
          </div>

          {canManage && (
            <div className="snip-card p-6">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="text-sm font-semibold text-slate-900">
                    Who can see this link
                  </h2>
                  <p className="mt-0.5 text-xs text-slate-500">
                    Workspace members see this automatically (Option A). Add individual company Viewers below (Option B).
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setShareOpen(true)}
                  className="snip-btn-secondary py-1.5 text-xs"
                >
                  <Plus className="h-3.5 w-3.5" />
                  Share with a viewer
                </button>
              </div>

              <div className="mt-5 space-y-2">
                <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  Through the workspace · Option A
                </div>
                <div className="rounded-lg border border-slate-200 px-4 py-3 text-xs text-slate-700">
                  Everyone in {workspace?.name ?? 'this workspace'}
                  {typeof workspace?.member_count === 'number' && ` · ${workspace.member_count} people`}
                </div>
                <div className="pt-2 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  Shared individually · Option B
                </div>
                {shares.length === 0 ? (
                  <div className="rounded-lg border border-dashed border-slate-200 px-4 py-5 text-center text-xs text-slate-500">
                    Not shared with anyone individually.
                  </div>
                ) : (
                  <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200">
                    {shares.map((s) => (
                      <li
                        key={s.share_id}
                        className="flex items-center justify-between gap-3 px-4 py-3 text-xs"
                      >
                        <div>
                          <div className="font-medium text-slate-900">
                            {s.full_name}{' '}
                            <span className="font-normal text-slate-500">({s.email})</span>
                          </div>
                          <div className="text-slate-500">
                            Viewer · until {formatShortDate(s.expires_at)} · shared by{' '}
                            {s.shared_by_name}
                          </div>
                        </div>
                        <button
                          type="button"
                          onClick={() => handleRevokeShare(s.user_id)}
                          className="inline-flex items-center gap-1 rounded-md border border-rose-200 px-2.5 py-1 text-xs font-medium text-rose-700 hover:bg-rose-50"
                        >
                          <Trash2 className="h-3 w-3" />
                          Remove
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          )}

          {canManage && (
            <div className="snip-card p-6">
              <h2 className="text-sm font-semibold text-slate-900">Activity</h2>
              <p className="mt-0.5 text-xs text-slate-500">
                Every change is logged with the name of the person who made it.
              </p>
              {activity.length === 0 ? (
                <p className="mt-4 text-xs text-slate-500">No activity yet.</p>
              ) : (
                <ol className="mt-4 space-y-3">
                  {activity.map((a) => {
                    const [headline, detail] = describeActivity(a.action, a.details).split('\n');
                    return (
                      <li key={a.id} className="text-xs">
                        <div className="text-slate-500">{formatDateTime(a.created_at)}</div>
                        <div className="text-slate-900">
                          <span className="font-medium">{a.actor_name}</span> {headline}
                        </div>
                        {detail && (
                          <div className="mt-0.5 break-all font-mono text-[11px] text-slate-500">{detail}</div>
                        )}
                      </li>
                    );
                  })}
                </ol>
              )}
            </div>
          )}
        </div>

        {/* QR Code Card */}
        <div className="snip-card flex flex-col items-center p-6 text-center">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
            <QrCode className="h-4 w-4 text-indigo-600" />
            QR code
          </div>
          <p className="mt-1 text-xs text-slate-500">
            Scan to test {displayShortPath(link.short_code)}
          </p>

          {qrUrl ? (
            <>
              <div className="mt-4 rounded-xl border border-slate-200 bg-white p-3">
                <img
                  src={qrUrl}
                  alt={`QR for ${link.short_code}`}
                  className="h-44 w-44 object-contain"
                />
              </div>
              <div className="mt-4 grid w-full grid-cols-2 gap-2">
                <a
                  href={qrUrl}
                  download={`snip-${link.short_code}-qr.png`}
                  className="snip-btn-secondary text-xs"
                >
                  <Download className="h-3.5 w-3.5" />
                  PNG
                </a>
                <button
                  type="button"
                  className="snip-btn-secondary text-xs"
                  onClick={() =>
                    downloadAuthed(
                      `/links/${link.id}/qr.svg?download=true`,
                      `snip-${link.short_code}-qr.svg`
                    ).catch(() => showToast('Could not download the SVG.', 'error'))
                  }
                >
                  <Download className="h-3.5 w-3.5" />
                  SVG
                </button>
              </div>
            </>
          ) : (
            <div className="mt-4 flex h-44 w-44 items-center justify-center rounded-xl border border-dashed border-slate-200 bg-slate-50 px-4 text-xs text-slate-400">
              QR preview unavailable
            </div>
          )}
        </div>
      </div>

      <EditLinkModal
        link={editOpen ? link : null}
        onClose={() => setEditOpen(false)}
        onUpdated={(updated) => setLink(updated)}
      />
      <Modal
        open={deleteOpen}
        onClose={() => setDeleteOpen(false)}
        title="Move to Trash?"
        subtitle={displayShortPath(link.short_code)}
        maxWidth="max-w-md"
      >
        <p className="text-sm text-slate-600">
          The short link stops working right away and visitors see a "410 Gone" page. You can
          restore it from Trash for 30 days; after that it is erased automatically.
        </p>
        <div className="mt-5 flex justify-end gap-2">
          <button type="button" onClick={() => setDeleteOpen(false)} className="snip-btn-secondary">
            Cancel
          </button>
          <button
            type="button"
            disabled={deleting}
            onClick={confirmDelete}
            className="inline-flex items-center justify-center gap-2 rounded-lg bg-rose-600 px-4 py-2 text-sm font-semibold text-white hover:bg-rose-700 disabled:opacity-60"
          >
            <Trash2 className="h-4 w-4" />
            {deleting ? 'Moving...' : 'Move to Trash'}
          </button>
        </div>
      </Modal>
      <ShareLinkModal
        link={shareOpen ? link : null}
        onClose={() => setShareOpen(false)}
        onShared={() => {
          loadShares();
          loadActivity();
        }}
      />
      <ChangeOwnerModal
        workspaceId={link.workspace_id}
        linkIds={ownerOpen ? [link.id] : []}
        onClose={() => setOwnerOpen(false)}
        onDone={() => {
          loadDetail();
          loadActivity();
        }}
      />
    </div>
  );
}
