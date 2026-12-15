import { useCallback, useEffect, useState } from 'react';
import { useOutletContext, useParams } from 'react-router-dom';
import { Trash2, UserPlus, Users } from 'lucide-react';
import { apiRequest, ApiError } from '../../api/client';
import { RoleBadge } from '../../components/Badges';
import { useToast } from '../../components/Toast';
import { getKnownUsersDirectory, useAuth } from '../../context/AuthContext';
import type { Workspace, WorkspaceMember, WorkspaceRole } from '../../types/api';
import { formatShortDate } from '../../utils/format';

interface WorkspaceOutletCtx {
  workspaces: Workspace[];
  selectedWsId: string;
}

export function PeoplePage() {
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

  const [members, setMembers] = useState<WorkspaceMember[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [targetUserId, setTargetUserId] = useState('');
  const [workspaceRole, setWorkspaceRole] = useState<WorkspaceRole>('MEMBER');
  const [adding, setAdding] = useState(false);

  const directory = user ? getKnownUsersDirectory(user.tenant_id) : [];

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

  useEffect(() => {
    loadMembers();
  }, [loadMembers]);

  async function handleAddMember(e: React.FormEvent) {
    e.preventDefault();
    if (!activeWsId) return;
    setAdding(true);
    try {
      const created = await apiRequest<WorkspaceMember>(
        `/workspaces/${activeWsId}/members`,
        {
          method: 'POST',
          body: {
            user_id: targetUserId.trim(),
            workspace_role: workspaceRole,
          },
        }
      );
      setMembers((prev) => [...prev, created]);
      setTargetUserId('');
      showToast('Member added to workspace.', 'success');
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Unable to add member.', 'error');
    } finally {
      setAdding(false);
    }
  }

  async function handleRemove(memberUserId: string) {
    if (!activeWsId) return;
    try {
      await apiRequest(`/workspaces/${activeWsId}/members/${memberUserId}`, {
        method: 'DELETE',
      });
      setMembers((prev) => prev.filter((m) => m.user_id !== memberUserId));
      showToast('Removed from workspace.', 'success');
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Failed to remove member.', 'error');
    }
  }

  function resolveUserInfo(uid: string) {
    const found = directory.find((d) => d.id === uid);
    return found
      ? { name: found.full_name, email: found.email }
      : { name: 'Workspace User', email: uid };
  }

  const eligibleKnownUsers = directory.filter(
    (entry) =>
      entry.id !== user?.user_id &&
      (!entry.role || entry.role === 'MEMBER' || entry.role === 'VIEWER') &&
      !members.some((m) => m.user_id === entry.id)
  );

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">
          {activeWs ? `People in ${activeWs.name}` : 'People in workspace'}
        </h1>
        <p className="mt-1 text-sm text-slate-500">
          Assign active company Members and Viewers to this workspace (Option A).
        </p>
      </div>

      {activeWsId && (
        <form onSubmit={handleAddMember} className="snip-card space-y-4 p-5">
          <div className="text-sm font-semibold text-slate-900">
            Add teammate to workspace
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-12">
            <div className="sm:col-span-6">
              <label className="mb-1 block text-xs font-medium text-slate-600">
                User UUID
              </label>
              <input
                type="text"
                required
                value={targetUserId}
                onChange={(e) => setTargetUserId(e.target.value)}
                placeholder="Paste active Member or Viewer UUID"
                className="snip-input py-2 font-mono text-xs"
              />
            </div>
            <div className="sm:col-span-3">
              <label className="mb-1 block text-xs font-medium text-slate-600">
                Workspace role
              </label>
              <select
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
                disabled={adding}
                className="snip-btn-primary w-full py-2"
              >
                <UserPlus className="h-4 w-4" />
                {adding ? 'Adding...' : 'Add'}
              </button>
            </div>
          </div>

          {eligibleKnownUsers.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5 text-xs">
              <span className="text-slate-500">Quick-pick:</span>
              {eligibleKnownUsers.map((u) => (
                <button
                  key={u.id}
                  type="button"
                  onClick={() => {
                    setTargetUserId(u.id);
                    if (u.role === 'VIEWER' || u.role === 'MEMBER') {
                      setWorkspaceRole(u.role);
                    }
                  }}
                  className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-slate-700 hover:bg-slate-100"
                >
                  {u.full_name} ({u.role || 'User'})
                </button>
              ))}
            </div>
          )}
        </form>
      )}

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          {error}
        </div>
      )}

      <div className="snip-card overflow-hidden">
        <div className="border-b border-slate-200 bg-slate-50 px-5 py-3 text-xs font-semibold uppercase tracking-wider text-slate-500">
          Workspace access · Option A ({members.length})
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
            <thead className="bg-slate-50/50 text-xs font-semibold uppercase tracking-wider text-slate-500">
              <tr>
                <th className="px-5 py-3">Person</th>
                <th className="px-4 py-3">Workspace role</th>
                <th className="px-4 py-3">Added</th>
                <th className="px-5 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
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
                    No members assigned yet. Add a Member or Viewer above.
                  </td>
                </tr>
              ) : (
                members.map((m) => {
                  const info = resolveUserInfo(m.user_id);
                  return (
                    <tr key={m.user_id} className="hover:bg-slate-50/70">
                      <td className="px-5 py-3.5">
                        <div className="font-medium text-slate-900">{info.name}</div>
                        <div className="font-mono text-xs text-slate-500">{info.email}</div>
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
                          onClick={() => handleRemove(m.user_id)}
                          className="inline-flex items-center gap-1 rounded-md border border-rose-200 px-2.5 py-1 text-xs font-medium text-rose-700 hover:bg-rose-50"
                        >
                          <Trash2 className="h-3 w-3" />
                          Remove
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
