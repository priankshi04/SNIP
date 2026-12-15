import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Copy, ExternalLink, QrCode, Search, Share2 } from 'lucide-react';
import { apiRequest, ApiError } from '../../api/client';
import { QrCodeModal } from '../../components/LinkModals';
import { useToast } from '../../components/Toast';
import { useAuth } from '../../context/AuthContext';
import type { SnipLink } from '../../types/api';
import { buildShortUrl, displayShortPath, formatShortDate } from '../../utils/format';

const SHARED_VIEWER_CACHE_KEY = 'snip_viewer_shared_links_v1';

function loadSharedList(userId?: string): SnipLink[] {
  if (!userId) return [];
  try {
    const raw = localStorage.getItem(`${SHARED_VIEWER_CACHE_KEY}_${userId}`);
    return raw ? (JSON.parse(raw) as SnipLink[]) : [];
  } catch {
    return [];
  }
}

function saveSharedList(userId: string, list: SnipLink[]) {
  localStorage.setItem(`${SHARED_VIEWER_CACHE_KEY}_${userId}`, JSON.stringify(list));
}

export function SharedWithMePage() {
  const { user } = useAuth();
  const { showToast } = useToast();

  const [sharedLinks, setSharedLinks] = useState<SnipLink[]>(() =>
    loadSharedList(user?.user_id)
  );
  const [lookupId, setLookupId] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [qrTarget, setQrTarget] = useState<SnipLink | null>(null);

  async function handleOpenSharedLink(e: React.FormEvent) {
    e.preventDefault();
    if (!lookupId.trim()) return;
    setError(null);
    setLoading(true);
    try {
      const link = await apiRequest<SnipLink>(`/links/${lookupId.trim()}`);
      const next = [link, ...sharedLinks.filter((l) => l.id !== link.id)];
      setSharedLinks(next);
      if (user) saveSharedList(user.user_id, next);
      setLookupId('');
      showToast(`Loaded shared link ${displayShortPath(link.short_code)}.`, 'success');
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.detail
          : 'This link was not found or your share has expired.'
      );
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">
          Shared with me
        </h1>
        <p className="mt-1 text-sm text-slate-500">
          Individual links shared with you outside your assigned workspaces (Option B).
        </p>
      </div>

      <form onSubmit={handleOpenSharedLink} className="snip-card p-5">
        <label className="mb-1.5 block text-xs font-medium text-slate-700">
          Open a shared link by Link ID
        </label>
        <div className="flex flex-col gap-2.5 sm:flex-row">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              required
              value={lookupId}
              onChange={(e) => setLookupId(e.target.value)}
              placeholder="Paste the shared link UUID"
              className="snip-input pl-9 font-mono text-xs"
            />
          </div>
          <button type="submit" disabled={loading} className="snip-btn-primary">
            {loading ? 'Checking...' : 'Open shared link'}
          </button>
        </div>
        {error && (
          <p className="mt-2 text-xs font-medium text-rose-600">{error}</p>
        )}
      </form>

      <div className="snip-card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
            <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wider text-slate-500">
              <tr>
                <th className="px-5 py-3.5">Short link</th>
                <th className="px-4 py-3.5">Destination</th>
                <th className="px-4 py-3.5">Created</th>
                <th className="px-5 py-3.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {sharedLinks.length === 0 ? (
                <tr>
                  <td colSpan={4} className="px-5 py-10 text-center text-slate-500">
                    <Share2 className="mx-auto mb-2 h-6 w-6 text-slate-300" />
                    No shared links opened yet. Paste a shared Link ID above to view it.
                  </td>
                </tr>
              ) : (
                sharedLinks.map((link) => (
                  <tr key={link.id} className="hover:bg-slate-50/70">
                    <td className="px-5 py-3.5">
                      <Link
                        to={`/links/${link.id}`}
                        className="font-mono text-sm font-semibold text-indigo-600 hover:underline"
                      >
                        {displayShortPath(link.short_code)}
                      </Link>
                    </td>
                    <td className="max-w-xs truncate px-4 py-3.5 text-xs text-slate-600">
                      {link.destination_url}
                    </td>
                    <td className="px-4 py-3.5 text-xs text-slate-500">
                      {formatShortDate(link.created_at)}
                    </td>
                    <td className="px-5 py-3.5 text-right">
                      <div className="inline-flex gap-1.5">
                        <button
                          type="button"
                          onClick={() => {
                            navigator.clipboard?.writeText(
                              buildShortUrl(link.short_code)
                            );
                            showToast('Short URL copied.', 'success');
                          }}
                          className="rounded-md border border-slate-200 p-1.5 text-slate-600 hover:bg-slate-50"
                          title="Copy short URL"
                        >
                          <Copy className="h-3.5 w-3.5" />
                        </button>
                        <a
                          href={buildShortUrl(`${link.short_code}+`)}
                          target="_blank"
                          rel="noreferrer"
                          className="rounded-md border border-slate-200 p-1.5 text-slate-600 hover:bg-slate-50"
                          title="Preview (+)"
                        >
                          <ExternalLink className="h-3.5 w-3.5" />
                        </a>
                        <button
                          type="button"
                          onClick={() => setQrTarget(link)}
                          className="rounded-md border border-slate-200 p-1.5 text-slate-600 hover:bg-slate-50"
                          title="QR Code"
                        >
                          <QrCode className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      <QrCodeModal link={qrTarget} onClose={() => setQrTarget(null)} />
    </div>
  );
}
