import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Copy, Download, ExternalLink, QrCode, Share2 } from 'lucide-react';
import { requestLinksExport } from '../../api/reports';
import { apiRequest, ApiError } from '../../api/client';
import { QrCodeModal } from '../../components/LinkModals';
import { useToast } from '../../components/Toast';
import type { SharedWithMeRow, SnipLink } from '../../types/api';
import { buildShortUrl, displayShortPath, formatShortDate } from '../../utils/format';

/**
 * "Shared with me" (PRD FRS5): single links people have shared with this Viewer,
 * who shared them and when access ends. Loaded from the API - nothing to paste.
 */
export function SharedWithMePage() {
  const { showToast } = useToast();

  const [rows, setRows] = useState<SharedWithMeRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [qrTarget, setQrTarget] = useState<SnipLink | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setRows(await apiRequest<SharedWithMeRow[]>('/links/shared-with-me'));
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Unable to load shared links.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  async function exportAll() {
    try {
      await requestLinksExport(null);
      showToast('Export queued. Find it under Reports when it is ready.', 'success');
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Could not queue the export.', 'error');
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Shared with me</h1>
          <p className="mt-1 text-sm text-slate-500">
            Single links people shared with you. You see stats for these links only; the
            rest of their workspace stays private. Access ends on the date shown.
          </p>
        </div>
        {rows.length > 0 && (
          <button type="button" onClick={exportAll} className="snip-btn-secondary">
            <Download className="h-4 w-4" />
            Export CSV
          </button>
        )}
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
                <th className="px-5 py-3.5">Short link</th>
                <th className="px-4 py-3.5">Destination</th>
                <th className="px-4 py-3.5">Workspace</th>
                <th className="px-4 py-3.5">Shared by</th>
                <th className="px-4 py-3.5">Access ends</th>
                <th className="px-5 py-3.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {loading ? (
                <tr>
                  <td colSpan={6} className="px-5 py-10 text-center text-slate-400">
                    Loading shared links...
                  </td>
                </tr>
              ) : rows.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-5 py-10 text-center text-slate-500">
                    <Share2 className="mx-auto mb-2 h-6 w-6 text-slate-300" />
                    Nothing has been shared with you yet. When someone shares a link with
                    you it shows up here.
                  </td>
                </tr>
              ) : (
                rows.map(({ share_id, link, workspace_name, shared_by_name, shared_at, expires_at }) => (
                  <tr key={share_id} className="hover:bg-slate-50/70">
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
                    <td className="px-4 py-3.5 text-xs text-slate-600">
                      {workspace_name || '—'}
                    </td>
                    <td className="px-4 py-3.5 text-xs text-slate-600">
                      {shared_by_name}
                      <div className="text-slate-400">{formatShortDate(shared_at)}</div>
                    </td>
                    <td className="px-4 py-3.5 text-xs text-slate-600">
                      until {formatShortDate(expires_at)}
                    </td>
                    <td className="px-5 py-3.5 text-right">
                      <div className="inline-flex gap-1.5">
                        <button
                          type="button"
                          onClick={() => {
                            navigator.clipboard?.writeText(buildShortUrl(link.short_code));
                            showToast('Short URL copied.', 'success');
                          }}
                          className="rounded-md border border-slate-200 p-1.5 text-slate-600 hover:bg-slate-50"
                          title="Copy short URL"
                          aria-label="Copy short URL"
                        >
                          <Copy className="h-3.5 w-3.5" />
                        </button>
                        <a
                          href={buildShortUrl(`${link.short_code}+`)}
                          target="_blank"
                          rel="noreferrer"
                          className="rounded-md border border-slate-200 p-1.5 text-slate-600 hover:bg-slate-50"
                          title="Preview (+)"
                          aria-label="Preview"
                        >
                          <ExternalLink className="h-3.5 w-3.5" />
                        </a>
                        <button
                          type="button"
                          onClick={() => setQrTarget(link)}
                          className="rounded-md border border-slate-200 p-1.5 text-slate-600 hover:bg-slate-50"
                          title="QR Code"
                          aria-label="QR code"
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
