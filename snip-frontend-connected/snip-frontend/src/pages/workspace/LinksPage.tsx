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
  RotateCcw,
  Search,
  Share2,
  Tags,
  Trash2,
  UserCog,
} from 'lucide-react';
import { requestLinksExport } from '../../api/reports';
import { apiRequest, ApiError } from '../../api/client';
import { AddTagModal, ChangeOwnerModal, ManageTagsModal } from '../../components/CoordinatorTools';
import { EditLinkModal, QrCodeModal, ShareLinkModal, parseTags } from '../../components/LinkModals';
import { Modal } from '../../components/Modal';
import { useToast } from '../../components/Toast';
import { useAuth } from '../../context/AuthContext';
import type { SnipLink, Workspace } from '../../types/api';
import { buildShortUrl, displayShortPath, formatShortDate } from '../../utils/format';

type SortKey = 'newest' | 'oldest' | 'clicks';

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
  const [scopeFilter, setScopeFilter] = useState<'ALL' | 'MINE' | 'DISABLED'>(
    user?.role === 'MEMBER' ? 'MINE' : 'ALL'
  );

  const [view, setView] = useState<'LIVE' | 'TRASH'>('LIVE');
  const [trash, setTrash] = useState<SnipLink[]>([]);
  const [sort, setSort] = useState<SortKey>('newest');
  const [tagFilter, setTagFilter] = useState('');
  const [ownerFilter, setOwnerFilter] = useState('');
  const [deleteTarget, setDeleteTarget] = useState<SnipLink | null>(null);
  const [deleting, setDeleting] = useState(false);

  // Quick create state
  const [destinationUrl, setDestinationUrl] = useState('');
  const [customAlias, setCustomAlias] = useState('');
  const [titleText, setTitleText] = useState('');
  const [tagsText, setTagsText] = useState('');
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  // Modals
  const [qrTarget, setQrTarget] = useState<SnipLink | null>(null);
  const [editTarget, setEditTarget] = useState<SnipLink | null>(null);
  const [shareTarget, setShareTarget] = useState<SnipLink | null>(null);

  // Coordinator tools (screen C3): select rows, bulk actions, reassign, manage tags
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [ownerTargets, setOwnerTargets] = useState<string[]>([]);
  const [tagTargets, setTagTargets] = useState<string[]>([]);
  const [bulkTrash, setBulkTrash] = useState(false);
  const [manageTagsOpen, setManageTagsOpen] = useState(false);

  const canCreate = user?.role === 'COORDINATOR' || user?.role === 'MEMBER';
  const hasTrash = canCreate;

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

  const loadTrash = useCallback(async () => {
    if (!activeWsId || !hasTrash) {
      setTrash([]);
      return;
    }
    try {
      setTrash(await apiRequest<SnipLink[]>(`/links/workspace/${activeWsId}/trash`));
    } catch {
      setTrash([]);
    }
  }, [activeWsId, hasTrash]);

  useEffect(() => {
    loadLinks();
  }, [loadLinks]);

  useEffect(() => {
    loadTrash();
  }, [loadTrash]);

  const allTags = useMemo(
    () => Array.from(new Set(links.flatMap((l) => l.tags ?? []))).sort(),
    [links]
  );
  const owners = useMemo(() => {
    const byId = new Map<string, string>();
    links.forEach((l) => byId.set(l.created_by, l.owner_name || 'Former teammate'));
    return Array.from(byId.entries());
  }, [links]);

  const filteredLinks = useMemo(() => {
    const q = search.trim().toLowerCase();
    const rows = links.filter((l) => {
      if (scopeFilter === 'MINE' && l.created_by !== user?.user_id) {
        return false;
      }
      if (scopeFilter === 'DISABLED' && !l.owner_disabled) {
        return false;
      }
      if (tagFilter && !(l.tags ?? []).includes(tagFilter)) return false;
      if (ownerFilter && l.created_by !== ownerFilter) return false;
      if (
        q &&
        !l.short_code.toLowerCase().includes(q) &&
        !l.destination_url.toLowerCase().includes(q) &&
        !(l.title ?? '').toLowerCase().includes(q)
      ) {
        return false;
      }
      return true;
    });
    rows.sort((a, b) => {
      if (sort === 'clicks') return (b.click_count ?? 0) - (a.click_count ?? 0);
      const diff = new Date(a.created_at).getTime() - new Date(b.created_at).getTime();
      return sort === 'oldest' ? diff : -diff;
    });
    return rows;
  }, [links, scopeFilter, search, sort, tagFilter, ownerFilter, user?.user_id]);

  async function handleQuickCreate(e: React.FormEvent) {
    e.preventDefault();
    if (!activeWsId) return;
    setCreateError(null);

    const alias = customAlias.trim();
    if (alias) {
      if (!/^[a-zA-Z0-9]+(-[a-zA-Z0-9]+)*$/.test(alias)) {
        setCreateError('Custom alias can contain only letters, numbers and single hyphens.');
        return;
      }
      if (alias.length > 40) {
        setCreateError('Custom aliases can be at most 40 characters.');
        return;
      }
      if (user?.role === 'MEMBER' && alias.length < 4) {
        setCreateError('Aliases of 3 characters or fewer are for Coordinators only.');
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
          title: titleText.trim() || undefined,
          tags: parseTags(tagsText),
        },
      });
      setLinks((prev) => [created, ...prev]);
      setDestinationUrl('');
      setCustomAlias('');
      setTitleText('');
      setTagsText('');
      showToast(`Created ${displayShortPath(created.short_code)}`, 'success');
    } catch (err) {
      setCreateError(err instanceof ApiError ? err.detail : 'Unable to create link.');
    } finally {
      setCreating(false);
    }
  }

  async function handleExportAll() {
    try {
      await requestLinksExport(activeWsId);
      showToast('Export queued. Find it under Reports when it is ready.', 'success');
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Could not queue the export.', 'error');
    }
  }

  function handleExportCsv() {
    const headers = ['short_code', 'short_url', 'title', 'destination_url', 'tags', 'clicks', 'created_at'];
    const rows = filteredLinks.map((l) => [
      l.short_code,
      buildShortUrl(l.short_code),
      `"${(l.title ?? '').replace(/"/g, '""')}"`,
      `"${l.destination_url.replace(/"/g, '""')}"`,
      `"${(l.tags ?? []).join(' ')}"`,
      String(l.click_count ?? 0),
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

  async function confirmDelete() {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      const gone = await apiRequest<SnipLink>(`/links/${deleteTarget.id}`, { method: 'DELETE' });
      setLinks((prev) => prev.filter((l) => l.id !== deleteTarget.id));
      setTrash((prev) => [gone, ...prev]);
      showToast(`${displayShortPath(deleteTarget.short_code)} moved to Trash. It now shows a 410 page.`, 'success');
      setDeleteTarget(null);
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Unable to delete link.', 'error');
    } finally {
      setDeleting(false);
    }
  }

  async function handleRestore(link: SnipLink) {
    try {
      const back = await apiRequest<SnipLink>(`/links/${link.id}/restore`, { method: 'POST' });
      setTrash((prev) => prev.filter((l) => l.id !== link.id));
      setLinks((prev) => [back, ...prev]);
      showToast(`${displayShortPath(link.short_code)} is live again.`, 'success');
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Unable to restore link.', 'error');
    }
  }

  const isWorkspaceCoordinator =
    user?.role === 'COORDINATOR' && (activeWs ? activeWs.created_by === user.user_id : true);
  const disabledOwnerCount = links.filter((l) => l.owner_disabled).length;
  const selectedIds = filteredLinks.filter((l) => selected.has(l.id)).map((l) => l.id);

  function toggleSelected(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function toggleAll() {
    setSelected(
      selectedIds.length === filteredLinks.length ? new Set() : new Set(filteredLinks.map((l) => l.id))
    );
  }

  async function reloadAll() {
    setSelected(new Set());
    await Promise.all([loadLinks(), loadTrash()]);
  }

  async function confirmBulkTrash() {
    setDeleting(true);
    try {
      const result = await apiRequest<{ done: number; skipped: { reason: string }[] }>('/links/bulk', {
        method: 'POST',
        body: { action: 'trash', link_ids: selectedIds },
      });
      showToast(
        result.skipped.length
          ? `Moved ${result.done} to Trash, skipped ${result.skipped.length}: ${result.skipped[0].reason}`
          : `Moved ${result.done} link${result.done === 1 ? '' : 's'} to Trash.`,
        result.skipped.length ? 'error' : 'success'
      );
      setBulkTrash(false);
      await reloadAll();
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Unable to move the links to Trash.', 'error');
    } finally {
      setDeleting(false);
    }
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

        <div className="flex flex-wrap gap-2">
          {isWorkspaceCoordinator && activeWsId && (
            <button type="button" onClick={() => setManageTagsOpen(true)} className="snip-btn-secondary">
              <Tags className="h-4 w-4" />
              Manage tags
            </button>
          )}
          {filteredLinks.length > 0 && (
            <button type="button" onClick={handleExportCsv} className="snip-btn-secondary">
              <Download className="h-4 w-4" />
              Export CSV
            </button>
          )}
          {filteredLinks.length > 0 && (
            <button type="button" onClick={handleExportAll} className="snip-btn-secondary" title="Built in the background; find it under Reports">
              <Download className="h-4 w-4" />
              Export all (background)
            </button>
          )}
        </div>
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
                        ? 'e.g. diwali-mix'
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

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <input
                type="text"
                maxLength={200}
                value={titleText}
                onChange={(e) => setTitleText(e.target.value)}
                placeholder="Title (optional), e.g. Diwali playlist"
                aria-label="Title"
                className="snip-input py-2 text-sm"
              />
              <input
                type="text"
                value={tagsText}
                onChange={(e) => setTagsText(e.target.value)}
                placeholder="Tags (optional), e.g. poster, festive"
                aria-label="Tags"
                className="snip-input py-2 text-sm"
              />
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
              <span>
                {user?.role === 'COORDINATOR'
                  ? 'Letters, numbers and hyphens, up to 40 characters. Aliases of 3 characters or fewer are Coordinator-only.'
                  : 'Custom aliases: 4 to 40 letters, numbers or hyphens. Leave blank for an auto-generated code.'}
              </span>
              {createError && (
                <span className="font-medium text-rose-600">{createError}</span>
              )}
            </div>
          </form>
        </div>
      )}

      {/* Links / Trash switch */}
      {hasTrash && (
        <div className="flex gap-1 border-b border-slate-200 text-sm">
          <button
            type="button"
            onClick={() => setView('LIVE')}
            className={`-mb-px border-b-2 px-3 py-2 font-medium ${
              view === 'LIVE'
                ? 'border-indigo-600 text-indigo-700'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            Links ({links.length})
          </button>
          <button
            type="button"
            onClick={() => setView('TRASH')}
            className={`-mb-px border-b-2 px-3 py-2 font-medium ${
              view === 'TRASH'
                ? 'border-indigo-600 text-indigo-700'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            {user?.role === 'MEMBER' ? 'My trash' : 'Trash'} ({trash.length})
          </button>
        </div>
      )}

      {view === 'LIVE' && (
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex flex-wrap gap-1.5">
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
            {isWorkspaceCoordinator && disabledOwnerCount > 0 && (
              <button
                type="button"
                onClick={() => setScopeFilter('DISABLED')}
                className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                  scopeFilter === 'DISABLED'
                    ? 'bg-indigo-600 text-white'
                    : 'bg-white text-slate-700 ring-1 ring-slate-200 hover:bg-slate-50'
                }`}
              >
                Owner disabled ({disabledOwnerCount})
              </button>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {owners.length > 1 && (
              <select
                aria-label="Filter by owner"
                value={ownerFilter}
                onChange={(e) => setOwnerFilter(e.target.value)}
                className="snip-input w-auto py-2 text-xs"
              >
                <option value="">All owners</option>
                {owners.map(([id, name]) => (
                  <option key={id} value={id}>
                    {name}
                  </option>
                ))}
              </select>
            )}
            {allTags.length > 0 && (
              <select
                aria-label="Filter by tag"
                value={tagFilter}
                onChange={(e) => setTagFilter(e.target.value)}
                className="snip-input w-auto py-2 text-xs"
              >
                <option value="">All tags</option>
                {allTags.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
            )}
            <select
              aria-label="Sort links"
              value={sort}
              onChange={(e) => setSort(e.target.value as SortKey)}
              className="snip-input w-auto py-2 text-xs"
            >
              <option value="newest">Newest first</option>
              <option value="oldest">Oldest first</option>
              <option value="clicks">Most clicks</option>
            </select>
            <div className="relative w-full sm:w-64">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search links, titles or URLs"
                aria-label="Search links"
                className="snip-input py-2 pl-9 text-xs"
              />
            </div>
          </div>
        </div>
      )}

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          {error}
        </div>
      )}

      {view === 'TRASH' ? (
        <div className="snip-card overflow-hidden">
          <p className="border-b border-slate-100 bg-slate-50 px-5 py-3 text-xs text-slate-600">
            Deleted links show a 410 page to visitors. You can restore them for 30 days; after that they are erased automatically.
            {user?.role === 'MEMBER' && ' You only see links you created.'}
          </p>
          <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
            <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wider text-slate-500">
              <tr>
                <th className="px-5 py-3.5">Short link</th>
                <th className="px-4 py-3.5">Owner</th>
                <th className="px-4 py-3.5">Deleted</th>
                <th className="px-4 py-3.5">Erased on</th>
                <th className="px-5 py-3.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {trash.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-5 py-10 text-center text-slate-500">
                    <Trash2 className="mx-auto mb-2 h-6 w-6 text-slate-300" />
                    Trash is empty.
                  </td>
                </tr>
              ) : (
                trash.map((link) => (
                  <tr key={link.id}>
                    <td className="px-5 py-3.5 font-mono text-sm text-slate-700">
                      {displayShortPath(link.short_code)}
                      {link.title && (
                        <div className="font-sans text-xs text-slate-500">{link.title}</div>
                      )}
                    </td>
                    <td className="px-4 py-3.5 text-xs text-slate-600">
                      {link.created_by === user?.user_id ? 'You' : link.owner_name || '—'}
                    </td>
                    <td className="px-4 py-3.5 text-xs text-slate-500">
                      {formatShortDate(link.deleted_at)}
                    </td>
                    <td className="px-4 py-3.5 text-xs text-slate-500">
                      {formatShortDate(link.purge_at)}
                    </td>
                    <td className="px-5 py-3.5 text-right">
                      <button
                        type="button"
                        onClick={() => handleRestore(link)}
                        className="inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-indigo-50/50 px-2.5 py-1 text-xs font-medium text-indigo-700 hover:bg-indigo-50"
                      >
                        <RotateCcw className="h-3 w-3" />
                        Restore
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="snip-card overflow-hidden">
          {isWorkspaceCoordinator && selectedIds.length > 0 && (
            <div
              role="toolbar"
              aria-label="Bulk actions"
              className="flex flex-wrap items-center gap-2 border-b border-indigo-100 bg-indigo-50/60 px-5 py-2.5 text-sm"
            >
              <span className="font-medium text-indigo-900">{selectedIds.length} selected</span>
              <button type="button" className="snip-btn-secondary px-3 py-1.5 text-xs" onClick={() => setTagTargets(selectedIds)}>
                <Tags className="h-3.5 w-3.5" />
                Add tag
              </button>
              <button type="button" className="snip-btn-secondary px-3 py-1.5 text-xs" onClick={() => setOwnerTargets(selectedIds)}>
                <UserCog className="h-3.5 w-3.5" />
                Change owner
              </button>
              <button
                type="button"
                className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-white px-3 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-50"
                onClick={() => setBulkTrash(true)}
              >
                <Trash2 className="h-3.5 w-3.5" />
                Move to trash
              </button>
            </div>
          )}
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
              <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wider text-slate-500">
                <tr>
                  {isWorkspaceCoordinator && (
                    <th className="w-10 px-4 py-3.5">
                      <input
                        type="checkbox"
                        aria-label="Select all links"
                        checked={filteredLinks.length > 0 && selectedIds.length === filteredLinks.length}
                        onChange={toggleAll}
                      />
                    </th>
                  )}
                  <th className="px-5 py-3.5">Short link</th>
                  <th className="px-4 py-3.5">Destination</th>
                  <th className="px-4 py-3.5">Owner</th>
                  <th className="px-4 py-3.5 text-right">Clicks</th>
                  <th className="px-4 py-3.5">Created</th>
                  <th className="px-5 py-3.5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {loading ? (
                  <tr>
                    <td colSpan={7} className="px-5 py-10 text-center text-slate-400">
                      Loading links...
                    </td>
                  </tr>
                ) : !activeWsId ? (
                  <tr>
                    <td colSpan={7} className="px-5 py-10 text-center text-slate-500">
                      Select or create a workspace to see its links.
                    </td>
                  </tr>
                ) : filteredLinks.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="px-5 py-10 text-center text-slate-500">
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
                        {isWorkspaceCoordinator && (
                          <td className="px-4 py-3.5">
                            <input
                              type="checkbox"
                              aria-label={`Select ${link.short_code}`}
                              checked={selected.has(link.id)}
                              onChange={() => toggleSelected(link.id)}
                            />
                          </td>
                        )}
                        <td className="px-5 py-3.5">
                          <Link
                            to={`/links/${link.id}`}
                            className="font-mono text-sm font-semibold text-indigo-600 hover:underline"
                          >
                            {displayShortPath(link.short_code)}
                          </Link>
                          {link.title && (
                            <div className="text-xs text-slate-600">{link.title}</div>
                          )}
                          {(link.tags ?? []).length > 0 && (
                            <div className="mt-1 flex flex-wrap gap-1">
                              {(link.tags ?? []).map((t) => (
                                <button
                                  key={t}
                                  type="button"
                                  onClick={() => setTagFilter(t)}
                                  className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-600 hover:bg-slate-200"
                                >
                                  #{t}
                                </button>
                              ))}
                            </div>
                          )}
                        </td>
                        <td className="max-w-xs px-4 py-3.5">
                          <div
                            className="truncate text-xs text-slate-600"
                            title={link.destination_url}
                          >
                            {link.destination_url}
                          </div>
                        </td>
                        <td className="whitespace-nowrap px-4 py-3.5 text-xs text-slate-600">
                          {isMine ? (
                            <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-800">
                              you
                            </span>
                          ) : (
                            <>
                              {link.owner_name || 'Former teammate'}
                              {link.owner_disabled && (
                                <span className="ml-1.5 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800">
                                  disabled
                                </span>
                              )}
                            </>
                          )}
                        </td>
                        <td className="px-4 py-3.5 text-right text-sm font-medium tabular-nums text-slate-800">
                          {(link.click_count ?? 0).toLocaleString()}
                        </td>
                        <td className="whitespace-nowrap px-4 py-3.5 text-xs text-slate-500">
                          {formatShortDate(link.created_at)}
                        </td>
                        <td className="px-5 py-3.5 text-right">
                          <div className="inline-flex flex-wrap justify-end gap-1.5">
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
                              title="Open safe preview (+)"
                              aria-label="Open safe preview"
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
                                {isWorkspaceCoordinator && link.owner_disabled && (
                                  <button
                                    type="button"
                                    onClick={() => setOwnerTargets([link.id])}
                                    className="inline-flex items-center gap-1 rounded-md border border-amber-200 bg-amber-50 px-2.5 py-1 text-xs font-medium text-amber-800 hover:bg-amber-100"
                                  >
                                    <UserCog className="h-3 w-3" />
                                    Reassign
                                  </button>
                                )}
                                <button
                                  type="button"
                                  onClick={() => setShareTarget(link)}
                                  className="inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-indigo-50/50 px-2.5 py-1 text-xs font-medium text-indigo-700 hover:bg-indigo-50"
                                >
                                  <Share2 className="h-3 w-3" />
                                  Share
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setDeleteTarget(link)}
                                  className="inline-flex items-center gap-1 rounded-md border border-rose-200 px-2.5 py-1 text-xs font-medium text-rose-700 hover:bg-rose-50"
                                >
                                  <Trash2 className="h-3 w-3" />
                                  Delete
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
      )}

      <QrCodeModal link={qrTarget} onClose={() => setQrTarget(null)} />
      <EditLinkModal
        link={editTarget}
        onClose={() => setEditTarget(null)}
        onUpdated={(updated) =>
          setLinks((prev) => prev.map((l) => (l.id === updated.id ? updated : l)))
        }
      />
      <ShareLinkModal link={shareTarget} onClose={() => setShareTarget(null)} />

      <ChangeOwnerModal
        workspaceId={activeWsId}
        linkIds={ownerTargets}
        onClose={() => setOwnerTargets([])}
        onDone={reloadAll}
      />
      <AddTagModal linkIds={tagTargets} onClose={() => setTagTargets([])} onDone={reloadAll} />
      <ManageTagsModal
        workspaceId={activeWsId}
        open={manageTagsOpen}
        onClose={() => setManageTagsOpen(false)}
        onChanged={loadLinks}
      />
      <Modal
        open={bulkTrash}
        onClose={() => setBulkTrash(false)}
        title={`Move ${selectedIds.length} link${selectedIds.length === 1 ? '' : 's'} to Trash?`}
        maxWidth="max-w-md"
      >
        <p className="text-sm text-slate-600">
          They stop working right away and visitors see a "410 Gone" page. You can restore them from
          Trash for 30 days; after that they are erased automatically.
        </p>
        <div className="mt-5 flex justify-end gap-2">
          <button type="button" onClick={() => setBulkTrash(false)} className="snip-btn-secondary">
            Cancel
          </button>
          <button
            type="button"
            disabled={deleting}
            onClick={confirmBulkTrash}
            className="inline-flex items-center justify-center gap-2 rounded-lg bg-rose-600 px-4 py-2 text-sm font-semibold text-white hover:bg-rose-700 disabled:opacity-60"
          >
            <Trash2 className="h-4 w-4" />
            {deleting ? 'Moving...' : 'Move to Trash'}
          </button>
        </div>
      </Modal>

      <Modal
        open={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
        title="Move to Trash?"
        subtitle={deleteTarget ? displayShortPath(deleteTarget.short_code) : undefined}
        maxWidth="max-w-md"
      >
        <p className="text-sm text-slate-600">
          The short link stops working right away and visitors see a "410 Gone" page. QR codes
          already printed will show it too. You can restore it from Trash for 30 days; after that it
          is erased automatically.
        </p>
        <div className="mt-5 flex justify-end gap-2">
          <button type="button" onClick={() => setDeleteTarget(null)} className="snip-btn-secondary">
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
    </div>
  );
}
