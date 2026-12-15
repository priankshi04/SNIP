import { useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  ArrowLeft,
  Copy,
  Download,
  ExternalLink,
  Info,
  Pencil,
  Plus,
  QrCode,
  Share2,
  Trash2,
} from 'lucide-react';
import { apiRequest, ApiError, fetchQrBlobUrl } from '../../api/client';
import {
  EditLinkModal,
  getCachedSharesForLink,
  removeCachedShare,
  ShareLinkModal,
} from '../../components/LinkModals';
import { useToast } from '../../components/Toast';
import { getKnownUsersDirectory, useAuth } from '../../context/AuthContext';
import type { LinkShare, SnipLink, Workspace } from '../../types/api';
import {
  buildShortUrl,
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
  const [shares, setShares] = useState<LinkShare[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [editOpen, setEditOpen] = useState(false);
  const [shareOpen, setShareOpen] = useState(false);

  const loadDetail = useCallback(async () => {
    if (!linkId) return;
    setLoading(true);
    setError(null);
    try {
      const data = await apiRequest<SnipLink>(`/links/${linkId}`);
      setLink(data);
      setShares(getCachedSharesForLink(data.id));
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
        // MinIO may not be running in every dev environment; keep UI resilient
      });
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [link]);

  const canManage =
    link &&
    ((user?.role === 'COORDINATOR' &&
      (!workspace || workspace.created_by === user.user_id)) ||
      (user?.role === 'MEMBER' && link.created_by === user.user_id));

  const directory = user ? getKnownUsersDirectory(user.tenant_id) : [];

  function resolveUserLabel(uid: string): string {
    const match = directory.find((d) => d.id === uid);
    return match ? `${match.full_name} (${match.email})` : uid;
  }

  async function handleRevokeShare(recipientUserId: string) {
    if (!link) return;
    try {
      await apiRequest(`/links/${link.id}/shares/${recipientUserId}`, {
        method: 'DELETE',
      });
      removeCachedShare(link.id, recipientUserId);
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
            <p className="mt-1 break-all text-sm text-slate-600">
              → {link.destination_url}
            </p>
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
            {canManage && (
              <>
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
                  Edit destination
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
          <div className="snip-card p-6">
            <h2 className="text-sm font-semibold text-slate-900">Link details</h2>
            <dl className="mt-4 grid grid-cols-1 gap-4 text-sm sm:grid-cols-2">
              <div>
                <dt className="text-xs text-slate-500">Link ID</dt>
                <dd className="mt-0.5 font-mono text-xs text-slate-800">{link.id}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Creator ID</dt>
                <dd className="mt-0.5 font-mono text-xs text-slate-800">
                  {resolveUserLabel(link.created_by)}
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
                  Shared individually · Option B
                </div>
                {shares.length === 0 ? (
                  <div className="rounded-lg border border-dashed border-slate-200 px-4 py-5 text-center text-xs text-slate-500">
                    No individual Viewer shares created from this browser yet.
                  </div>
                ) : (
                  <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200">
                    {shares.map((s) => (
                      <li
                        key={s.id}
                        className="flex items-center justify-between gap-3 px-4 py-3 text-xs"
                      >
                        <div>
                          <div className="font-medium text-slate-900">
                            {resolveUserLabel(s.user_id)}
                          </div>
                          <div className="text-slate-500">
                            Access until {formatShortDate(s.expires_at)}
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
              <a
                href={qrUrl}
                download={`snip-${link.short_code}-qr.png`}
                className="snip-btn-secondary mt-4 w-full text-xs"
              >
                <Download className="h-3.5 w-3.5" />
                Download PNG
              </a>
            </>
          ) : (
            <div className="mt-4 flex h-44 w-44 items-center justify-center rounded-xl border border-dashed border-slate-200 bg-slate-50 px-4 text-xs text-slate-400">
              QR preview unavailable (check MinIO storage)
            </div>
          )}
        </div>
      </div>

      <EditLinkModal
        link={editOpen ? link : null}
        onClose={() => setEditOpen(false)}
        onUpdated={(updated) => setLink(updated)}
      />
      <ShareLinkModal
        link={shareOpen ? link : null}
        onClose={() => setShareOpen(false)}
        onShared={(newShare) =>
          setShares((prev) => [newShare, ...prev.filter((s) => s.user_id !== newShare.user_id)])
        }
      />
    </div>
  );
}
