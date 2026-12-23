import { useEffect, useState } from 'react';
import { apiRequest, ApiError } from '../api/client';
import type { BulkResult, OwnerCandidate, TagCount } from '../types/api';
import { Modal } from './Modal';
import { useToast } from './Toast';

/**
 * Coordinator tools from the "Links" screen: change owner / reassign (one link or
 * many), add a tag to the selected links, and manage tags across the workspace.
 * People are picked by name and email, never by id.
 */

export function ChangeOwnerModal({
  workspaceId,
  linkIds,
  title,
  onClose,
  onDone,
}: {
  workspaceId: string;
  linkIds: string[];
  title?: string;
  onClose: () => void;
  onDone: () => void;
}) {
  const open = linkIds.length > 0;
  const { showToast } = useToast();
  const [candidates, setCandidates] = useState<OwnerCandidate[]>([]);
  const [ownerId, setOwnerId] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setOwnerId('');
    setError(null);
    apiRequest<OwnerCandidate[]>(`/links/workspace/${workspaceId}/owner-candidates`)
      .then(setCandidates)
      .catch((err) => setError(err instanceof ApiError ? err.detail : 'Could not load people.'));
  }, [open, workspaceId]);

  async function submit() {
    if (!ownerId) return;
    setBusy(true);
    setError(null);
    try {
      const result = await apiRequest<BulkResult>('/links/bulk', {
        method: 'POST',
        body: { action: 'change_owner', link_ids: linkIds, user_id: ownerId },
      });
      showToast(
        result.skipped.length
          ? `Changed ${result.done}, skipped ${result.skipped.length}: ${result.skipped[0].reason}`
          : `Owner changed on ${result.done} link${result.done === 1 ? '' : 's'}.`,
        result.skipped.length ? 'error' : 'success'
      );
      onDone();
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Could not change the owner.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={title ?? (linkIds.length === 1 ? 'Change owner' : `Change owner of ${linkIds.length} links`)}
      subtitle="The new owner can edit, delete and share these links. The old owner loses that right."
      maxWidth="max-w-md"
    >
      <label className="mb-1 block text-xs font-medium text-slate-600" htmlFor="new-owner">
        New owner
      </label>
      <select
        id="new-owner"
        value={ownerId}
        onChange={(e) => setOwnerId(e.target.value)}
        className="snip-input py-2 text-sm"
      >
        <option value="">Choose a person...</option>
        {candidates.map((c) => (
          <option key={c.user_id} value={c.user_id}>
            {c.full_name} · {c.email} · {c.role === 'COORDINATOR' ? 'Coordinator' : 'Member'}
          </option>
        ))}
      </select>
      <p className="mt-2 text-xs text-slate-500">
        Only active Members and Coordinators of this workspace are listed.
      </p>
      {error && <p className="mt-3 text-sm font-medium text-rose-600">{error}</p>}
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" onClick={onClose} className="snip-btn-secondary">
          Cancel
        </button>
        <button type="button" disabled={!ownerId || busy} onClick={submit} className="snip-btn-primary">
          {busy ? 'Saving...' : 'Change owner'}
        </button>
      </div>
    </Modal>
  );
}

export function AddTagModal({
  linkIds,
  onClose,
  onDone,
}: {
  linkIds: string[];
  onClose: () => void;
  onDone: () => void;
}) {
  const open = linkIds.length > 0;
  const { showToast } = useToast();
  const [tag, setTag] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setTag('');
      setError(null);
    }
  }, [open]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!tag.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const result = await apiRequest<BulkResult>('/links/bulk', {
        method: 'POST',
        body: { action: 'add_tag', link_ids: linkIds, tag: tag.trim() },
      });
      showToast(
        result.skipped.length
          ? `Tagged ${result.done}, skipped ${result.skipped.length}: ${result.skipped[0].reason}`
          : `Tag added to ${result.done} link${result.done === 1 ? '' : 's'}.`,
        result.skipped.length ? 'error' : 'success'
      );
      onDone();
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Could not add the tag.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={`Add a tag to ${linkIds.length} link${linkIds.length === 1 ? '' : 's'}`}
      maxWidth="max-w-md"
    >
      <form onSubmit={submit}>
        <label className="mb-1 block text-xs font-medium text-slate-600" htmlFor="bulk-tag">
          Tag
        </label>
        <input
          id="bulk-tag"
          value={tag}
          onChange={(e) => setTag(e.target.value)}
          maxLength={30}
          placeholder="e.g. festive"
          className="snip-input py-2 text-sm"
          autoFocus
        />
        {error && <p className="mt-3 text-sm font-medium text-rose-600">{error}</p>}
        <div className="mt-5 flex justify-end gap-2">
          <button type="button" onClick={onClose} className="snip-btn-secondary">
            Cancel
          </button>
          <button type="submit" disabled={!tag.trim() || busy} className="snip-btn-primary">
            {busy ? 'Adding...' : 'Add tag'}
          </button>
        </div>
      </form>
    </Modal>
  );
}

export function ManageTagsModal({
  workspaceId,
  open,
  onClose,
  onChanged,
}: {
  workspaceId: string;
  open: boolean;
  onClose: () => void;
  onChanged: () => void;
}) {
  const { showToast } = useToast();
  const [tags, setTags] = useState<TagCount[]>([]);
  const [renaming, setRenaming] = useState<string | null>(null);
  const [newName, setNewName] = useState('');
  const [error, setError] = useState<string | null>(null);

  async function load() {
    try {
      setTags(await apiRequest<TagCount[]>(`/links/workspace/${workspaceId}/tags`));
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Could not load tags.');
    }
  }

  useEffect(() => {
    if (open) {
      setRenaming(null);
      setError(null);
      load();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, workspaceId]);

  async function rename(oldTag: string) {
    if (!newName.trim()) return;
    try {
      await apiRequest(`/links/workspace/${workspaceId}/tags/rename`, {
        method: 'POST',
        body: { old: oldTag, new: newName.trim() },
      });
      showToast(`Renamed #${oldTag}.`, 'success');
      setRenaming(null);
      await load();
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Could not rename the tag.');
    }
  }

  async function remove(tag: string) {
    try {
      await apiRequest(`/links/workspace/${workspaceId}/tags/delete`, { method: 'POST', body: { tag } });
      showToast(`Removed #${tag} from every link.`, 'success');
      await load();
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Could not remove the tag.');
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Manage tags"
      subtitle="Renaming or removing a tag changes every link in this workspace that uses it."
      maxWidth="max-w-lg"
    >
      {tags.length === 0 ? (
        <p className="text-sm text-slate-500">No tags yet.</p>
      ) : (
        <ul className="divide-y divide-slate-100">
          {tags.map((t) => (
            <li key={t.tag} className="flex items-center justify-between gap-3 py-2.5 text-sm">
              {renaming === t.tag ? (
                <>
                  <input
                    value={newName}
                    onChange={(e) => setNewName(e.target.value)}
                    maxLength={30}
                    aria-label={`New name for ${t.tag}`}
                    className="snip-input w-48 py-1.5 text-sm"
                    autoFocus
                  />
                  <span className="flex gap-2">
                    <button type="button" className="snip-btn-primary px-3 py-1.5 text-xs" onClick={() => rename(t.tag)}>
                      Save
                    </button>
                    <button type="button" className="snip-btn-secondary px-3 py-1.5 text-xs" onClick={() => setRenaming(null)}>
                      Cancel
                    </button>
                  </span>
                </>
              ) : (
                <>
                  <span>
                    <span className="font-medium text-slate-800">#{t.tag}</span>
                    <span className="ml-2 text-xs text-slate-500">
                      {t.count} link{t.count === 1 ? '' : 's'}
                    </span>
                  </span>
                  <span className="flex gap-2">
                    <button
                      type="button"
                      className="rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      onClick={() => {
                        setRenaming(t.tag);
                        setNewName(t.tag);
                      }}
                    >
                      Rename
                    </button>
                    <button
                      type="button"
                      className="rounded-md border border-rose-200 px-2.5 py-1 text-xs font-medium text-rose-700 hover:bg-rose-50"
                      onClick={() => remove(t.tag)}
                    >
                      Remove
                    </button>
                  </span>
                </>
              )}
            </li>
          ))}
        </ul>
      )}
      {error && <p className="mt-3 text-sm font-medium text-rose-600">{error}</p>}
    </Modal>
  );
}
