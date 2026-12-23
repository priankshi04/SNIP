import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, Check, Copy, Link2, Sparkles } from 'lucide-react';
import { apiRequest, ApiError } from '../../api/client';
import { useToast } from '../../components/Toast';
import { useAuth } from '../../context/AuthContext';
import type { SnipLink, Workspace } from '../../types/api';
import { buildShortUrl, displayShortPath, formatRelativeTime } from '../../utils/format';

export function MemberHomePage() {
  const { user } = useAuth();
  const { showToast } = useToast();

  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [selectedWsId, setSelectedWsId] = useState('');
  const [recentLinks, setRecentLinks] = useState<SnipLink[]>([]);
  const [loading, setLoading] = useState(true);

  const [destinationUrl, setDestinationUrl] = useState('');
  const [customAlias, setCustomAlias] = useState('');
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      setLoading(true);
      try {
        const wsList = await apiRequest<Workspace[]>('/workspaces');
        if (cancelled) return;
        setWorkspaces(wsList);
        if (wsList.length > 0) {
          const initialId = wsList[0].id;
          setSelectedWsId(initialId);
          const links = await apiRequest<SnipLink[]>(`/links/workspace/${initialId}`);
          if (!cancelled) setRecentLinks(links.slice(0, 6));
        }
      } catch {
        // non-blocking
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    load();
    return () => {
      cancelled = true;
    };
  }, []);

  async function handleQuickCreate(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedWsId) return;
    setCreateError(null);
    setCreating(true);
    try {
      const created = await apiRequest<SnipLink>('/links', {
        method: 'POST',
        body: {
          workspace_id: selectedWsId,
          destination_url: destinationUrl.trim(),
          custom_alias: customAlias.trim() || undefined,
        },
      });
      setRecentLinks((prev) => [created, ...prev].slice(0, 6));
      setDestinationUrl('');
      setCustomAlias('');
      showToast(`Created ${displayShortPath(created.short_code)}`, 'success');
    } catch (err) {
      setCreateError(err instanceof ApiError ? err.detail : 'Unable to create short link.');
    } finally {
      setCreating(false);
    }
  }

  const hasCreatedLink = recentLinks.some((l) => l.created_by === user?.user_id);

  const checklist = [
    { done: true, label: 'Set your password & verify email' },
    { done: workspaces.length > 0, label: 'Join a workspace assigned by your Coordinator' },
    { done: hasCreatedLink, label: 'Create your first short link' },
  ];
  const doneCount = checklist.filter((c) => c.done).length;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">
          Welcome back, {user?.full_name.split(' ')[0]}
        </h1>
        <p className="mt-1 text-sm text-slate-500">
          Shorten URLs inside your assigned workspaces and share links with your team.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        {/* Quick Shorten Card matching PDF p10 */}
        <div className="snip-card p-6 lg:col-span-2">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
            <Link2 className="h-4 w-4 text-indigo-600" />
            Shorten a link
          </div>

          {workspaces.length === 0 && !loading ? (
            <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-600">
              You haven’t been added to a workspace yet. Ask a Coordinator to add you to a workspace so you can create short links.
            </div>
          ) : (
            <form onSubmit={handleQuickCreate} className="mt-4 space-y-4">
              {createError && (
                <div className="rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-800">
                  {createError}
                </div>
              )}

              <div>
                <label className="mb-1.5 block text-xs font-medium text-slate-700">
                  Workspace
                </label>
                <select
                  value={selectedWsId}
                  onChange={(e) => setSelectedWsId(e.target.value)}
                  className="snip-input py-2"
                >
                  {workspaces.map((ws) => (
                    <option key={ws.id} value={ws.id}>
                      {ws.name}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="mb-1.5 block text-xs font-medium text-slate-700">
                  Destination URL
                </label>
                <input
                  type="url"
                  required
                  value={destinationUrl}
                  onChange={(e) => setDestinationUrl(e.target.value)}
                  placeholder="https://example.com/launch-page"
                  className="snip-input"
                />
              </div>

              <div>
                <label className="mb-1.5 block text-xs font-medium text-slate-700">
                  Custom alias (optional)
                </label>
                <div className="flex items-center overflow-hidden rounded-lg border border-slate-300 focus-within:border-indigo-600 focus-within:ring-2 focus-within:ring-indigo-600/20">
                  <span className="border-r border-slate-200 bg-slate-50 px-3 py-2.5 font-mono text-xs text-slate-500">
                    snip.to/
                  </span>
                  <input
                    type="text"
                    value={customAlias}
                    onChange={(e) => setCustomAlias(e.target.value)}
                    placeholder="springlaunch (4–40 chars)"
                    className="w-full px-3 py-2.5 text-sm text-slate-900 focus:outline-none"
                  />
                </div>
                <p className="mt-1 text-xs text-slate-400">
                  Member custom aliases need 4 to 40 letters, numbers or hyphens. Leave blank for a random 7-character code.
                </p>
              </div>

              <button type="submit" disabled={creating} className="snip-btn-primary">
                {creating ? 'Creating...' : 'Create link'}
              </button>
            </form>
          )}
        </div>

        {/* Getting Started Card matching PDF p10 */}
        <div className="snip-card p-6">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
              <Sparkles className="h-4 w-4 text-indigo-600" />
              Getting started
            </div>
            <span className="rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-semibold text-indigo-700">
              {doneCount} of {checklist.length} done
            </span>
          </div>

          <ul className="mt-4 space-y-3">
            {checklist.map((item) => (
              <li key={item.label} className="flex items-start gap-2.5 text-sm">
                <span
                  className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full ${
                    item.done
                      ? 'bg-emerald-100 text-emerald-700'
                      : 'border border-slate-300 text-transparent'
                  }`}
                >
                  <Check className="h-3 w-3" />
                </span>
                <span className={item.done ? 'text-slate-500 line-through' : 'text-slate-800'}>
                  {item.label}
                </span>
              </li>
            ))}
          </ul>
        </div>
      </div>

      {/* Recent links feed */}
      <div className="snip-card overflow-hidden">
        <div className="flex items-center justify-between border-b border-slate-100 px-6 py-4">
          <h2 className="text-sm font-semibold text-slate-900">Recent links</h2>
          {selectedWsId && (
            <Link
              to={`/workspaces/${selectedWsId}/links`}
              className="inline-flex items-center gap-1 text-xs font-medium text-indigo-600 hover:text-indigo-700"
            >
              All links
              <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          )}
        </div>

        {recentLinks.length === 0 ? (
          <div className="px-6 py-8 text-center text-sm text-slate-500">
            No links created in this workspace yet.
          </div>
        ) : (
          <ul className="divide-y divide-slate-100">
            {recentLinks.map((link) => (
              <li
                key={link.id}
                className="flex flex-wrap items-center justify-between gap-3 px-6 py-3.5 hover:bg-slate-50/70"
              >
                <div className="min-w-0">
                  <Link
                    to={`/links/${link.id}`}
                    className="font-mono text-sm font-semibold text-indigo-600 hover:underline"
                  >
                    {displayShortPath(link.short_code)}
                  </Link>
                  <div className="truncate text-xs text-slate-500">
                    {link.destination_url}
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <span className="text-xs text-slate-400">
                    {formatRelativeTime(link.created_at)}
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      navigator.clipboard?.writeText(buildShortUrl(link.short_code));
                      showToast('Short URL copied.', 'success');
                    }}
                    className="rounded-md border border-slate-200 p-1.5 text-slate-600 hover:bg-slate-100"
                    title="Copy short URL"
                  >
                    <Copy className="h-3.5 w-3.5" />
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
