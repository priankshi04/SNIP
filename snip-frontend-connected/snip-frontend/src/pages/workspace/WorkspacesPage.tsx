import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Archive,
  ArrowRight,
  FolderKanban,
  Plus,
  Users,
} from 'lucide-react';
import { apiRequest, ApiError } from '../../api/client';
import { Modal } from '../../components/Modal';
import { useToast } from '../../components/Toast';
import { useAuth } from '../../context/AuthContext';
import type { Workspace } from '../../types/api';
import { formatShortDate } from '../../utils/format';

export function WorkspacesPage() {
  const { user } = useAuth();
  const { showToast } = useToast();

  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [createOpen, setCreateOpen] = useState(false);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [peopleText, setPeopleText] = useState('');
  const [peopleRole, setPeopleRole] = useState<'MEMBER' | 'VIEWER'>('MEMBER');
  const [creating, setCreating] = useState(false);
  const [createErr, setCreateErr] = useState<string | null>(null);

  const [archiveTarget, setArchiveTarget] = useState<Workspace | null>(null);
  const [archiving, setArchiving] = useState(false);

  const isCoordinator = user?.role === 'COORDINATOR';

  const loadWorkspaces = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await apiRequest<Workspace[]>('/workspaces');
      setWorkspaces(list);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Unable to load workspaces.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadWorkspaces();
  }, [loadWorkspaces]);

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    setCreateErr(null);
    setCreating(true);
    try {
      const ws = await apiRequest<Workspace>('/workspaces', {
        method: 'POST',
        body: {
          name: name.trim(),
          description: description.trim() || null,
          members: peopleText
            .split(/[\s,;]+/)
            .map((e) => e.trim().toLowerCase())
            .filter(Boolean)
            .map((email) => ({ email, workspace_role: peopleRole })),
        },
      });
      setWorkspaces((prev) => [ws, ...prev]);
      setCreateOpen(false);
      setName('');
      setDescription('');
      setPeopleText('');
      showToast(`Workspace "${ws.name}" created.`, 'success');
      if (ws.skipped_members && ws.skipped_members.length > 0) {
        showToast(
          `Not added (not an active person in your company): ${ws.skipped_members.join(', ')}`,
          'error'
        );
      }
    } catch (err) {
      setCreateErr(err instanceof ApiError ? err.detail : 'Failed to create workspace.');
    } finally {
      setCreating(false);
    }
  }

  async function handleArchive() {
    if (!archiveTarget) return;
    setArchiving(true);
    try {
      await apiRequest<Workspace>(`/workspaces/${archiveTarget.id}/archive`, {
        method: 'PATCH',
      });
      setWorkspaces((prev) => prev.filter((w) => w.id !== archiveTarget.id));
      showToast(`"${archiveTarget.name}" archived.`, 'success');
      setArchiveTarget(null);
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Unable to archive workspace.', 'error');
    } finally {
      setArchiving(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">
            {user?.role === 'MEMBER' ? 'Your workspaces' : 'Workspaces'}
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            {isCoordinator
              ? `${workspaces.length} workspace${workspaces.length === 1 ? '' : 's'} created by you.`
              : user?.role === 'VIEWER'
              ? 'You have read-only view access to workspaces assigned to you.'
              : `You are assigned to ${workspaces.length} workspace${
                  workspaces.length === 1 ? '' : 's'
                }.`}
          </p>
        </div>

        {isCoordinator && (
          <button
            type="button"
            onClick={() => {
              setCreateErr(null);
              setCreateOpen(true);
            }}
            className="snip-btn-primary"
          >
            <Plus className="h-4 w-4" />
            New workspace
          </button>
        )}
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          {error}
        </div>
      )}

      {loading ? (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {[1, 2].map((n) => (
            <div key={n} className="snip-card h-40 animate-pulse bg-slate-100/70" />
          ))}
        </div>
      ) : workspaces.length === 0 ? (
        <div className="snip-card flex flex-col items-center px-6 py-12 text-center">
          <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600">
            <FolderKanban className="h-6 w-6" />
          </div>
          <h2 className="mt-4 text-base font-semibold text-slate-900">
            No workspaces yet
          </h2>
          <p className="mt-1 max-w-sm text-sm text-slate-500">
            {isCoordinator
              ? 'Create your first workspace to organize links and invite Members and Viewers.'
              : 'Ask your Coordinator to assign you to a workspace.'}
          </p>
          {isCoordinator && (
            <button
              type="button"
              onClick={() => setCreateOpen(true)}
              className="snip-btn-primary mt-5"
            >
              <Plus className="h-4 w-4" />
              Create workspace
            </button>
          )}
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
          {workspaces.map((ws) => (
            <div
              key={ws.id}
              className="snip-card flex flex-col justify-between p-6 transition hover:border-indigo-200"
            >
              <div>
                <div className="flex items-start justify-between gap-3">
                  <h2 className="text-lg font-semibold text-slate-900">{ws.name}</h2>
                  <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-medium text-slate-600">
                    {ws.my_role === 'VIEWER'
                      ? 'Viewer'
                      : ws.my_role === 'MEMBER'
                      ? 'Member'
                      : 'Coordinator'}
                  </span>
                </div>
                <p className="mt-1.5 line-clamp-2 text-sm text-slate-600">
                  {ws.description || 'No description added.'}
                </p>
                <dl className="mt-4 flex flex-wrap gap-x-6 gap-y-1 text-xs text-slate-600">
                  <div>
                    <dt className="inline text-slate-400">Links </dt>
                    <dd className="inline font-semibold tabular-nums text-slate-800">
                      {ws.link_count ?? 0}
                    </dd>
                  </div>
                  <div>
                    <dt className="inline text-slate-400">People </dt>
                    <dd className="inline font-semibold tabular-nums text-slate-800">
                      {ws.member_count ?? 0}
                    </dd>
                  </div>
                  {ws.coordinator_name && (
                    <div>
                      <dt className="inline text-slate-400">Coordinator </dt>
                      <dd className="inline font-semibold text-slate-800">
                        {ws.created_by === user?.user_id ? 'You' : ws.coordinator_name}
                      </dd>
                    </div>
                  )}
                </dl>
                <div className="mt-2 text-xs text-slate-400">
                  Created {formatShortDate(ws.created_at)}
                </div>
              </div>

              <div className="mt-5 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-4">
                <div className="flex flex-wrap gap-2">
                  <Link
                    to={`/workspaces/${ws.id}/links`}
                    className="inline-flex items-center gap-1 rounded-lg bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100"
                  >
                    Open links
                    <ArrowRight className="h-3.5 w-3.5" />
                  </Link>
                  {isCoordinator && (
                    <Link
                      to={`/workspaces/${ws.id}/people`}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                    >
                      <Users className="h-3.5 w-3.5" />
                      Manage people
                    </Link>
                  )}
                </div>

                {isCoordinator && (
                  <button
                    type="button"
                    onClick={() => setArchiveTarget(ws)}
                    className="inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-xs font-medium text-slate-500 hover:bg-rose-50 hover:text-rose-700"
                    title="Archive workspace"
                  >
                    <Archive className="h-3.5 w-3.5" />
                    Archive
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* New Workspace Modal matching PDF p2 */}
      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="New workspace"
        subtitle="Create a space for team short links and access permissions."
      >
        <form onSubmit={handleCreate} className="space-y-4">
          {createErr && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-800">
              {createErr}
            </div>
          )}

          <div>
            <label className="mb-1.5 block text-sm font-medium text-slate-700">
              Workspace name
            </label>
            <input
              type="text"
              required
              minLength={2}
              maxLength={150}
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Diwali Campaign"
              className="snip-input"
            />
          </div>

          <div>
            <label className="mb-1.5 block text-sm font-medium text-slate-700">
              Description (optional)
            </label>
            <textarea
              rows={3}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Seasonal promo links and partner redirects"
              className="snip-input"
            />
          </div>

          <div>
            <label className="mb-1.5 block text-sm font-medium text-slate-700">
              Initial people (optional)
            </label>
            <div className="flex gap-2">
              <textarea
                rows={2}
                value={peopleText}
                onChange={(e) => setPeopleText(e.target.value)}
                placeholder="meena@acme.in, ravi@acme.in"
                aria-label="Initial people emails"
                className="snip-input flex-1"
              />
              <select
                aria-label="Role for initial people"
                value={peopleRole}
                onChange={(e) => setPeopleRole(e.target.value as 'MEMBER' | 'VIEWER')}
                className="snip-input w-28 self-start"
              >
                <option value="MEMBER">Member</option>
                <option value="VIEWER">Viewer</option>
              </select>
            </div>
            <p className="mt-1 text-xs text-slate-500">
              Work emails of active people in your company. You can add more later under People.
            </p>
          </div>

          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5 text-xs text-slate-600">
            <div className="font-semibold text-slate-800">Who can do what here</div>
            <ul className="mt-1.5 space-y-1">
              <li>
                <strong>Coordinator (you):</strong> Add/remove people, create 1–3 char aliases, edit & share any workspace link.
              </li>
              <li>
                <strong>Member:</strong> Create links (4+ char aliases) & edit/share their own links.
              </li>
              <li>
                <strong>Viewer:</strong> View workspace links and download QR codes.
              </li>
            </ul>
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setCreateOpen(false)}
              className="snip-btn-secondary"
            >
              Cancel
            </button>
            <button type="submit" disabled={creating} className="snip-btn-primary">
              {creating ? 'Creating...' : 'Create workspace'}
            </button>
          </div>
        </form>
      </Modal>

      {/* Archive confirmation modal */}
      <Modal
        open={Boolean(archiveTarget)}
        onClose={() => setArchiveTarget(null)}
        title={`Archive "${archiveTarget?.name || ''}"?`}
        subtitle="Archived workspaces stop accepting new links and member changes."
      >
        <div className="flex justify-end gap-2 pt-2">
          <button
            type="button"
            onClick={() => setArchiveTarget(null)}
            className="snip-btn-secondary"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={handleArchive}
            disabled={archiving}
            className="snip-btn-danger"
          >
            {archiving ? 'Archiving...' : 'Archive workspace'}
          </button>
        </div>
      </Modal>
    </div>
  );
}
