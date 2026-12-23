import { useCallback, useEffect, useRef, useState } from 'react';
import { useOutletContext, useParams } from 'react-router-dom';
import { Search, Trash2, UserPlus, Users, X } from 'lucide-react';
import { apiRequest, ApiError } from '../../api/client';
import { RoleBadge } from '../../components/Badges';
import { useToast } from '../../components/Toast';
import type {
  EligiblePerson,
  PeopleOverview,
  Workspace,
  WorkspaceMember,
  WorkspaceRole,
} from '../../types/api';
import { formatShortDate } from '../../utils/format';

interface WorkspaceOutletCtx {
  workspaces: Workspace[];
  selectedWsId: string;
}

export function PeoplePage() {
  const { workspaceId: routeWsId } = useParams();
  const outletCtx = useOutletContext<WorkspaceOutletCtx | undefined>();
  const { showToast } = useToast();

  const activeWsId =
    routeWsId ||
    outletCtx?.selectedWsId ||
    outletCtx?.workspaces?.[0]?.id ||
    localStorage.getItem('snip_active_ws') ||
    '';
  const activeWs = outletCtx?.workspaces?.find((w) => w.id === activeWsId);

  const [members, setMembers] = useState<WorkspaceMember[]>([]);
  const [overview, setOverview] = useState<PeopleOverview>({ locked: [], shared_viewers: [] });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Add-person picker: search by name or email, then choose from the results.
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<EligiblePerson[]>([]);
  const [searching, setSearching] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [selected, setSelected] = useState<EligiblePerson | null>(null);
  const [workspaceRole, setWorkspaceRole] = useState<WorkspaceRole>('MEMBER');
  const [adding, setAdding] = useState(false);
  const searchSeq = useRef(0);

  const loadMembers = useCallback(async () => {
    if (!activeWsId) {
      setMembers([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const data = await apiRequest<WorkspaceMember[]>(
        `/workspaces/${activeWsId}/members`
      );
      setMembers(data);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.detail : 'Unable to load workspace members.'
      );
    } finally {
      setLoading(false);
    }
  }, [activeWsId]);

  const loadOverview = useCallback(async () => {
    if (!activeWsId) {
      setOverview({ locked: [], shared_viewers: [] });
      return;
    }
    try {
      const data = await apiRequest<Partial<PeopleOverview>>(`/workspaces/${activeWsId}/people`);
      setOverview({ locked: data.locked ?? [], shared_viewers: data.shared_viewers ?? [] });
    } catch {
      setOverview({ locked: [], shared_viewers: [] });
    }
  }, [activeWsId]);

  useEffect(() => {
    loadMembers();
    loadOverview();
  }, [loadMembers, loadOverview]);

  async function addSharedViewerToWorkspace(viewer: { full_name: string; email: string }) {
    try {
      await apiRequest(`/workspaces/${activeWsId}/members`, {
        method: 'POST',
        body: { email: viewer.email, workspace_role: 'VIEWER' },
      });
      showToast(`${viewer.full_name} now sees every link in this workspace.`, 'success');
      await Promise.all([loadMembers(), loadOverview()]);
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Unable to add to the workspace.', 'error');
    }
  }

  async function removeViewerShares(viewer: { user_id: string; full_name: string }) {
    try {
      await apiRequest(`/workspaces/${activeWsId}/viewers/${viewer.user_id}/shares`, { method: 'DELETE' });
      showToast(`Removed ${viewer.full_name}'s shared links.`, 'success');
      await loadOverview();
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Unable to remove the shares.', 'error');
    }
  }

  // Reset the picker when switching workspace.
  useEffect(() => {
    setQuery('');
    setResults([]);
    setSelected(null);
    setPickerOpen(false);
  }, [activeWsId]);

  // Debounced search; stale responses are ignored.
  useEffect(() => {
    const term = query.trim();
    if (!activeWsId || selected || term.length < 1) {
      setResults([]);
      setSearching(false);
      return;
    }

    const seq = ++searchSeq.current;
    setSearching(true);
    const timer = window.setTimeout(async () => {
      try {
        const rows = await apiRequest<EligiblePerson[]>(
          `/workspaces/${activeWsId}/members/eligible?search=${encodeURIComponent(term)}&limit=8`
        );
        if (seq === searchSeq.current) setResults(rows);
      } catch {
        if (seq === searchSeq.current) setResults([]);
      } finally {
        if (seq === searchSeq.current) setSearching(false);
      }
    }, 250);

    return () => window.clearTimeout(timer);
  }, [query, activeWsId, selected, members.length]);

  function choose(person: EligiblePerson) {
    setSelected(person);
    setWorkspaceRole(person.company_role);
    setQuery('');
    setResults([]);
    setPickerOpen(false);
  }

  async function handleAddMember(e: React.FormEvent) {
    e.preventDefault();
    if (!activeWsId || !selected) return;
    setAdding(true);
    try {
      const created = await apiRequest<WorkspaceMember>(
        `/workspaces/${activeWsId}/members`,
        {
          method: 'POST',
          body: {
            email: selected.email,
            workspace_role: workspaceRole,
          },
        }
      );
      setMembers((prev) => [...prev, created]);
      loadOverview();
      setSelected(null);
      showToast(`${created.full_name} added to the workspace.`, 'success');
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Unable to add member.', 'error');
    } finally {
      setAdding(false);
    }
  }

  async function handleRemove(member: WorkspaceMember) {
    if (!activeWsId) return;
    try {
      await apiRequest(`/workspaces/${activeWsId}/members/${member.user_id}`, {
        method: 'DELETE',
      });
      setMembers((prev) => prev.filter((m) => m.user_id !== member.user_id));
      loadOverview();
      showToast(`${member.full_name} removed from the workspace.`, 'success');
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Failed to remove member.', 'error');
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">
          {activeWs ? `People in ${activeWs.name}` : 'People in workspace'}
        </h1>
        <p className="mt-1 text-sm text-slate-500">
          Members and Viewers here see every link in this workspace (Option A). Only
          people your admin has already invited and who have joined can be added.
        </p>
      </div>

      {activeWsId && (
        <form onSubmit={handleAddMember} className="snip-card space-y-4 p-5">
          <div className="text-sm font-semibold text-slate-900">
            Add someone to this workspace
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-12">
            <div className="relative sm:col-span-6">
              <label
                htmlFor="people-search"
                className="mb-1 block text-xs font-medium text-slate-600"
              >
                Name or email
              </label>

              {selected ? (
                <div className="flex items-center justify-between gap-2 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-2">
                  <div className="min-w-0">
                    <div className="truncate text-sm font-medium text-slate-900">
                      {selected.full_name}
                    </div>
                    <div className="truncate text-xs text-slate-500">{selected.email}</div>
                  </div>
                  <button
                    type="button"
                    onClick={() => setSelected(null)}
                    aria-label="Choose someone else"
                    className="rounded-md p-1 text-slate-500 hover:bg-white"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </div>
              ) : (
                <>
                  <div className="relative">
                    <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                    <input
                      id="people-search"
                      type="text"
                      autoComplete="off"
                      value={query}
                      onChange={(e) => {
                        setQuery(e.target.value);
                        setPickerOpen(true);
                      }}
                      onFocus={() => setPickerOpen(true)}
                      placeholder="Start typing a name or email, e.g. meena"
                      className="snip-input py-2 pl-9 text-sm"
                    />
                  </div>

                  {pickerOpen && query.trim() && (
                    <ul
                      role="listbox"
                      className="absolute z-10 mt-1 max-h-64 w-full overflow-auto rounded-lg border border-slate-200 bg-white shadow-lg"
                    >
                      {searching && (
                        <li className="px-3 py-2.5 text-xs text-slate-400">Searching...</li>
                      )}
                      {!searching && results.length === 0 && (
                        <li className="px-3 py-2.5 text-xs text-slate-500">
                          No one found. They may already be in this workspace, still need
                          to accept their invite, or have a different role. Ask your admin
                          to invite them first.
                        </li>
                      )}
                      {results.map((p) => (
                        <li key={p.user_id} role="option" aria-selected="false">
                          <button
                            type="button"
                            onClick={() => choose(p)}
                            className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left hover:bg-slate-50"
                          >
                            <span className="min-w-0">
                              <span className="block truncate text-sm font-medium text-slate-900">
                                {p.full_name}
                              </span>
                              <span className="block truncate text-xs text-slate-500">
                                {p.email}
                              </span>
                            </span>
                            <RoleBadge role={p.company_role} />
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                </>
              )}
            </div>

            <div className="sm:col-span-3">
              <label
                htmlFor="people-role"
                className="mb-1 block text-xs font-medium text-slate-600"
              >
                Role in this workspace
              </label>
              <select
                id="people-role"
                value={workspaceRole}
                onChange={(e) => setWorkspaceRole(e.target.value as WorkspaceRole)}
                className="snip-input py-2"
              >
                <option value="MEMBER">Member</option>
                <option value="VIEWER">Viewer</option>
              </select>
            </div>

            <div className="flex items-end sm:col-span-3">
              <button
                type="submit"
                disabled={adding || !selected}
                className="snip-btn-primary w-full py-2 disabled:opacity-50"
              >
                <UserPlus className="h-4 w-4" />
                {adding ? 'Adding...' : 'Add to workspace'}
              </button>
            </div>
          </div>

          <p className="text-xs text-slate-500">
            Only admins choose someone's company role (Coordinator / Member / Viewer).
            Here you choose who is in this workspace, and whether they act as a Member or
            a Viewer inside it.
          </p>
        </form>
      )}

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          {error}
        </div>
      )}

      <div className="snip-card overflow-hidden">
        <div className="border-b border-slate-200 bg-slate-50 px-5 py-3 text-xs font-semibold uppercase tracking-wider text-slate-500">
          Workspace access · Option A (sees every link) · {members.length + overview.locked.length}
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
            <thead className="bg-slate-50/50 text-xs font-semibold uppercase tracking-wider text-slate-500">
              <tr>
                <th className="px-5 py-3">Person</th>
                <th className="px-4 py-3">Role here</th>
                <th className="px-4 py-3">Added</th>
                <th className="px-5 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {overview.locked.map((p) => (
                <tr key={`locked-${p.user_id}`} className="bg-slate-50/40">
                  <td className="px-5 py-3.5">
                    <div className="font-medium text-slate-900">
                      {p.full_name}
                      {p.is_you && <span className="ml-1 font-normal text-slate-500">(you)</span>}
                    </div>
                    <div className="text-xs text-slate-500">{p.email}</div>
                  </td>
                  <td className="px-4 py-3.5">
                    <RoleBadge role={p.role} />
                  </td>
                  <td className="px-4 py-3.5 text-xs text-slate-400">—</td>
                  <td className="px-5 py-3.5 text-right text-xs text-slate-400">Can't remove</td>
                </tr>
              ))}
              {loading ? (
                <tr>
                  <td colSpan={4} className="px-5 py-10 text-center text-slate-400">
                    Loading workspace members...
                  </td>
                </tr>
              ) : members.length === 0 ? (
                <tr>
                  <td colSpan={4} className="px-5 py-10 text-center text-slate-500">
                    <Users className="mx-auto mb-2 h-6 w-6 text-slate-300" />
                    No one added yet. Search for a Member or Viewer above.
                  </td>
                </tr>
              ) : (
                members.map((m) => (
                  <tr key={m.user_id} className="hover:bg-slate-50/70">
                    <td className="px-5 py-3.5">
                      <div className="font-medium text-slate-900">{m.full_name}</div>
                      <div className="text-xs text-slate-500">{m.email}</div>
                    </td>
                    <td className="px-4 py-3.5">
                      <RoleBadge role={m.workspace_role} />
                    </td>
                    <td className="px-4 py-3.5 text-xs text-slate-500">
                      {formatShortDate(m.added_at)}
                    </td>
                    <td className="px-5 py-3.5 text-right">
                      <button
                        type="button"
                        onClick={() => handleRemove(m)}
                        className="inline-flex items-center gap-1 rounded-md border border-rose-200 px-2.5 py-1 text-xs font-medium text-rose-700 hover:bg-rose-50"
                      >
                        <Trash2 className="h-3 w-3" />
                        Remove
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      <div className="snip-card overflow-hidden">
        <div className="border-b border-slate-200 bg-slate-50 px-5 py-3">
          <div className="text-xs font-semibold uppercase tracking-wider text-slate-500">
            Shared individual links · Option B ({overview.shared_viewers.length})
          </div>
          <div className="mt-0.5 text-xs text-slate-500">
            Viewers who see only specific links, not the whole workspace.
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
            <thead className="bg-slate-50/50 text-xs font-semibold uppercase tracking-wider text-slate-500">
              <tr>
                <th className="px-5 py-3">Viewer</th>
                <th className="px-4 py-3">Links shared</th>
                <th className="px-4 py-3">Shared by</th>
                <th className="px-5 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {overview.shared_viewers.length === 0 ? (
                <tr>
                  <td colSpan={4} className="px-5 py-8 text-center text-slate-500">
                    No single links are shared with Viewers from this workspace.
                  </td>
                </tr>
              ) : (
                overview.shared_viewers.map((v) => (
                  <tr key={v.user_id} className="hover:bg-slate-50/70">
                    <td className="px-5 py-3.5">
                      <div className="font-medium text-slate-900">{v.full_name}</div>
                      <div className="text-xs text-slate-500">{v.email}</div>
                    </td>
                    <td className="px-4 py-3.5 font-mono text-xs text-slate-700">
                      {v.links.map((l) => l.short_code).join(', ')}
                    </td>
                    <td className="px-4 py-3.5 text-xs text-slate-600">
                      {Array.from(new Set(v.links.map((l) => l.shared_by_name))).join(', ')}
                    </td>
                    <td className="px-5 py-3.5 text-right">
                      <div className="inline-flex gap-1.5">
                        <button
                          type="button"
                          onClick={() => addSharedViewerToWorkspace(v)}
                          className="rounded-md border border-indigo-200 bg-indigo-50/50 px-2.5 py-1 text-xs font-medium text-indigo-700 hover:bg-indigo-50"
                        >
                          Add to workspace
                        </button>
                        <button
                          type="button"
                          onClick={() => removeViewerShares(v)}
                          className="rounded-md border border-rose-200 px-2.5 py-1 text-xs font-medium text-rose-700 hover:bg-rose-50"
                        >
                          Remove shares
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
    </div>
  );
}
