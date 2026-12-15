import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useOutletContext, useParams } from 'react-router-dom';
import {
  Copy,
  Download,
  ExternalLink,
  Link2,
  Pencil,
  Plus,
  QrCode,
  Search,
  Share2,
} from 'lucide-react';
import { apiRequest, ApiError } from '../../api/client';
import { EditLinkModal, QrCodeModal, ShareLinkModal } from '../../components/LinkModals';
import { useToast } from '../../components/Toast';
import { useAuth } from '../../context/AuthContext';
import type { SnipLink, Workspace } from '../../types/api';
import { buildShortUrl, displayShortPath, formatShortDate } from '../../utils/format';

interface WorkspaceOutletCtx {
  workspaces: Workspace[];
  selectedWsId: string;
}

export function LinksPage() {
  const { workspaceId: routeWsId } = useParams();
  const outletCtx = useOutletContext<WorkspaceOutletCtx | undefined>();
  const { user } = useAuth();
  const { showToast } = useToast();

  const activeWsId =
    routeWsId ||
    outletCtx?.selectedWsId ||
    outletCtx?.workspaces?.[0]?.id ||
    localStorage.getItem('snip_active_ws') ||
    '';
  const activeWs = outletCtx?.workspaces?.find((w) => w.id === activeWsId);

  const [links, setLinks] = useState<SnipLink[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [search, setSearch] = useState('');
  const [scopeFilter, setScopeFilter] = useState<'ALL' | 'MINE'>(
    user?.role === 'MEMBER' ? 'MINE' : 'ALL'
  );

  // Quick create state
  const [destinationUrl, setDestinationUrl] = useState('');
  const [customAlias, setCustomAlias] = useState('');
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  // Modals
  const [qrTarget, setQrTarget] = useState<SnipLink | null>(null);
  const [editTarget, setEditTarget] = useState<SnipLink | null>(null);
  const [shareTarget, setShareTarget] = useState<SnipLink | null>(null);

  const canCreate = user?.role === 'COORDINATOR' || user?.role === 'MEMBER';

  const loadLinks = useCallback(async () => {
    if (!activeWsId) {
      setLinks([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const data = await apiRequest<SnipLink[]>(`/links/workspace/${activeWsId}`);
      setLinks(data);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Unable to load workspace links.');
    } finally {
      setLoading(false);
    }
  }, [activeWsId]);

  useEffect(() => {
    loadLinks();
  }, [loadLinks]);

  const filteredLinks = useMemo(() => {
    const q = search.trim().toLowerCase();
    return links.filter((l) => {
      if (scopeFilter === 'MINE' && l.created_by !== user?.user_id) {
        return false;
      }
      if (
        q &&
        !l.short_code.toLowerCase().includes(q) &&
        !l.destination_url.toLowerCase().includes(q)
      ) {
        return false;
      }
      return true;
    });
  }, [links, scopeFilter, search, user?.user_id]);

  async function handleQuickCreate(e: React.FormEvent) {
    e.preventDefault();
    if (!activeWsId) return;
    setCreateError(null);

    const alias = customAlias.trim();
    if (alias) {
      if (!/^[a-zA-Z0-9]+$/.test(alias)) {
        setCreateError('Custom alias can contain only letters and numbers.');
        return;
      }
      if (user?.role === 'COORDINATOR' && alias.length > 3) {
        setCreateError('Coordinator custom aliases cannot exceed 3 characters.');
        return;
      }
      if (user?.role === 'MEMBER' && (alias.length < 4 || alias.length > 40)) {
        setCreateError('Member custom aliases must be 4 to 40 characters.');
        return;
      }
    }

    setCreating(true);
    try {
      const created = await apiRequest<SnipLink>('/links', {
        method: 'POST',
        body: {
          workspace_id: activeWsId,
          destination_url: destinationUrl.trim(),
          custom_alias: alias || undefined,
        },
      });
      setLinks((prev) => [created, ...prev]);
      setDestinationUrl('');
      setCustomAlias('');
      showToast(`Created ${displayShortPath(created.short_code)}`, 'success');
    } catch (err) {
      setCreateError(err instanceof ApiError ? err.detail : 'Unable to create link.');
    } finally {
      setCreating(false);
    }
  }

  function handleExportCsv() {
    const headers = ['short_code', 'short_url', 'destination_url', 'is_custom_alias', 'created_at'];
    const rows = filteredLinks.map((l) => [
      l.short_code,
      buildShortUrl(l.short_code),
      `"${l.destination_url.replace(/"/g, '""')}"`,
      String(l.is_custom_alias),
      l.created_at,
    ]);
    const csv = [headers.join(','), ...rows.map((r) => r.join(','))].join('\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `snip-links-${activeWs?.name || 'workspace'}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  function canModifyLink(link: SnipLink): boolean {
    if (user?.role === 'COORDINATOR') {
      return activeWs ? activeWs.created_by === user.user_id : true;
    }
    if (user?.role === 'MEMBER') {
      return link.created_by === user.user_id;
    }
    return false;
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">
            {activeWs ? `${activeWs.name} · Links` : 'Links'}
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            {user?.role === 'VIEWER'
              ? 'Read-only access to workspace short links and QR codes.'
              : 'Create, inspect, edit, and share workspace short links.'}
          </p>
        </div>

        {filteredLinks.length > 0 && (
          <button type="button" onClick={handleExportCsv} className="snip-btn-secondary">
            <Download className="h-4 w-4" />
            Export CSV
          </button>
        )}
      </div>

      {/* Inline quick-create bar matching PDF p3 & p9 */}
      {canCreate && activeWsId && (
        <div className="snip-card p-5">
          <form onSubmit={handleQuickCreate} className="space-y-3">
            <div className="grid grid-cols-1 gap-3 lg:grid-cols-12">
              <div className="lg:col-span-6">
                <label className="mb-1 block text-xs font-medium text-slate-600">
                  Destination URL
                </label>
                <input
                  type="url"
                  required
                  value={destinationUrl}
                  onChange={(e) => setDestinationUrl(e.target.value)}
                  placeholder="https://example.com/landing-page"
                  className="snip-input py-2"
                />
              </div>

              <div className="lg:col-span-4">
                <label className="mb-1 block text-xs font-medium text-slate-600">
                  Short link (optional)
                </label>
                <div className="flex items-center overflow-hidden rounded-lg border border-slate-300 focus-within:border-indigo-600 focus-within:ring-2 focus-within:ring-indigo-600/20">
                  <span className="border-r border-slate-200 bg-slate-50 px-2.5 py-2 font-mono text-xs text-slate-500">
                    snip.to/
                  </span>
                  <input
                    type="text"
                    value={customAlias}
                    onChange={(e) => setCustomAlias(e.target.value)}
                    placeholder={
                      user?.role === 'COORDINATOR'
                        ? 'e.g. hi (1–3 chars)'
                        : 'e.g. promo26 (4+ chars)'
                    }
                    className="w-full px-3 py-2 text-sm text-slate-900 focus:outline-none"
                  />
                </div>
              </div>

              <div className="flex items-end lg:col-span-2">
                <button
                  type="submit"
                  disabled={creating}
                  className="snip-btn-primary w-full py-2"
                >
                  <Plus className="h-4 w-4" />
                  {creating ? 'Creating...' : 'Create link'}
                </button>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
              <span>
                {user?.role === 'COORDINATOR'
                  ? 'Coordinators can reserve short 1–3 character alphanumeric aliases.'
                  : 'Custom aliases require 4 to 40 alphanumeric characters. Leave blank for auto-generated codes.'}
              </span>
              {createError && (
                <span className="font-medium text-rose-600">{createError}</span>
              )}
            </div>
          </form>
        </div>
      )}

      {/* Search & Filter pills */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex gap-1.5">
          <button
            type="button"
            onClick={() => setScopeFilter('ALL')}
            className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
              scopeFilter === 'ALL'
                ? 'bg-indigo-600 text-white'
                : 'bg-white text-slate-700 ring-1 ring-slate-200 hover:bg-slate-50'
            }`}
          >
            All ({links.length})
          </button>
          {canCreate && (
            <button
              type="button"
              onClick={() => setScopeFilter('MINE')}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                scopeFilter === 'MINE'
                  ? 'bg-indigo-600 text-white'
                  : 'bg-white text-slate-700 ring-1 ring-slate-200 hover:bg-slate-50'
              }`}
            >
              {user?.role === 'MEMBER' ? 'Mine' : 'Created by me'} (
              {links.filter((l) => l.created_by === user?.user_id).length})
            </button>
          )}
        </div>

        <div className="relative w-full sm:w-72">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search short links or URLs"
            className="snip-input py-2 pl-9 text-xs"
          />
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          {error}
        </div>
      )}

      {/* Links table */}
      <div className="snip-card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
            <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wider text-slate-500">
              <tr>
                <th className="px-5 py-3.5">Short link</th>
                <th className="px-4 py-3.5">Destination</th>
                <th className="px-4 py-3.5">Type</th>
                <th className="px-4 py-3.5">Created</th>
                <th className="px-5 py-3.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {loading ? (
                <tr>
                  <td colSpan={5} className="px-5 py-10 text-center text-slate-400">
                    Loading links...
                  </td>
                </tr>
              ) : !activeWsId ? (
                <tr>
                  <td colSpan={5} className="px-5 py-10 text-center text-slate-500">
                    Select or create a workspace to see its links.
                  </td>
                </tr>
              ) : filteredLinks.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-5 py-10 text-center text-slate-500">
                    <Link2 className="mx-auto mb-2 h-6 w-6 text-slate-300" />
                    No links found in this view.
                  </td>
                </tr>
              ) : (
                filteredLinks.map((link) => {
                  const isMine = link.created_by === user?.user_id;
                  const editable = canModifyLink(link);
                  return (
                    <tr
                      key={link.id}
                      className={`hover:bg-slate-50/70 ${
                        user?.role === 'MEMBER' && isMine ? 'bg-emerald-50/35' : ''
                      }`}
                    >
                      <td className="px-5 py-3.5">
                        <div className="flex items-center gap-2">
                          <Link
                            to={`/links/${link.id}`}
                            className="font-mono text-sm font-semibold text-indigo-600 hover:underline"
                          >
                            {displayShortPath(link.short_code)}
                          </Link>
                          {isMine && (
                            <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-800">
                              you
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="max-w-xs px-4 py-3.5">
                        <div
                          className="truncate text-xs text-slate-600"
                          title={link.destination_url}
                        >
                          {link.destination_url}
                        </div>
                      </td>
                      <td className="px-4 py-3.5">
                        <span
                          className={`inline-flex rounded-full px-2 py-0.5 text-[11px] font-medium ${
                            link.is_custom_alias
                              ? 'bg-indigo-50 text-indigo-700'
                              : 'bg-slate-100 text-slate-600'
                          }`}
                        >
                          {link.is_custom_alias ? 'Custom alias' : 'Random'}
                        </span>
                      </td>
                      <td className="whitespace-nowrap px-4 py-3.5 text-xs text-slate-500">
                        {formatShortDate(link.created_at)}
                      </td>
                      <td className="px-5 py-3.5 text-right">
                        <div className="inline-flex flex-wrap justify-end gap-1.5">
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
                            title="Open safe preview (+)"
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

                          {editable ? (
                            <>
                              <button
                                type="button"
                                onClick={() => setEditTarget(link)}
                                className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                              >
                                <Pencil className="h-3 w-3" />
                                Edit
                              </button>
                              <button
                                type="button"
                                onClick={() => setShareTarget(link)}
                                className="inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-indigo-50/50 px-2.5 py-1 text-xs font-medium text-indigo-700 hover:bg-indigo-50"
                              >
                                <Share2 className="h-3 w-3" />
                                Share
                              </button>
                            </>
                          ) : (
                            <Link
                              to={`/links/${link.id}`}
                              className="inline-flex items-center rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-600 hover:bg-slate-50"
                            >
                              View only
                            </Link>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      <QrCodeModal link={qrTarget} onClose={() => setQrTarget(null)} />
      <EditLinkModal
        link={editTarget}
        onClose={() => setEditTarget(null)}
        onUpdated={(updated) =>
          setLinks((prev) => prev.map((l) => (l.id === updated.id ? updated : l)))
        }
      />
      <ShareLinkModal link={shareTarget} onClose={() => setShareTarget(null)} />
    </div>
  );
}
