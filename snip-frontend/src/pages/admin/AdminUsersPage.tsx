import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Ban,
  ChevronLeft,
  ChevronRight,
  KeyRound,
  Plus,
  RefreshCw,
  Search,
  ShieldAlert,
  UserCheck,
  UserCog,
} from 'lucide-react';
import { apiRequest, ApiError } from '../../api/client';
import { RoleBadge, StatusBadge } from '../../components/Badges';
import { Modal } from '../../components/Modal';
import { useToast } from '../../components/Toast';
import {
  getInviteMetaMap,
  saveInviteMeta,
  upsertKnownUsers,
  useAuth,
} from '../../context/AuthContext';
import type {
  AdminUser,
  AdminUserActionResponse,
  AdminUserListResponse,
  InvitationCreateResponse,
  InviteExpiryHours,
  RoleUpdateResponse,
  UserRole,
} from '../../types/api';
import { addHoursIso, formatRelativeTime } from '../../utils/format';

const PAGE_SIZE = 20;

export function AdminUsersPage() {
  const { user: currentUser } = useAuth();
  const { showToast } = useToast();

  const [users, setUsers] = useState<AdminUser[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [search, setSearch] = useState('');
  const [roleFilter, setRoleFilter] = useState<string>('');
  const [statusFilter, setStatusFilter] = useState<string>('');

  const [inviteMetaMap, setInviteMetaMap] = useState(() => getInviteMetaMap());

  // Modals
  const [disableTarget, setDisableTarget] = useState<AdminUser | null>(null);
  const [roleTarget, setRoleTarget] = useState<AdminUser | null>(null);
  const [nextRole, setNextRole] = useState<UserRole>('MEMBER');
  const [resendTarget, setResendTarget] = useState<AdminUser | null>(null);
  const [resendExpiry, setResendExpiry] = useState<InviteExpiryHours>(24);
  const [manualInviteId, setManualInviteId] = useState('');
  const [revokeTarget, setRevokeTarget] = useState<AdminUser | null>(null);
  const [modalBusy, setModalBusy] = useState(false);

  const loadUsers = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams({
        limit: String(PAGE_SIZE),
        offset: String(offset),
      });
      if (search.trim()) params.set('search', search.trim());
      if (roleFilter) params.set('role', roleFilter);
      if (statusFilter) params.set('status', statusFilter);

      const data = await apiRequest<AdminUserListResponse>(
        `/admin/users?${params.toString()}`
      );
      setUsers(data.users);
      setTotal(data.total);
      setInviteMetaMap(getInviteMetaMap());
      if (currentUser) {
        upsertKnownUsers(
          currentUser.tenant_id,
          data.users.map((u) => ({
            id: u.id,
            full_name: u.full_name,
            email: u.email,
            role: u.role,
          }))
        );
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to load users.');
    } finally {
      setLoading(false);
    }
  }, [offset, search, roleFilter, statusFilter, currentUser]);

  useEffect(() => {
    loadUsers();
  }, [loadUsers]);

  const counts = useMemo(() => {
    let active = 0;
    let pending = 0;
    let disabled = 0;
    for (const u of users) {
      if (u.status === 'ACTIVE') active += 1;
      else if (u.status === 'PENDING') pending += 1;
      else if (u.status === 'DISABLED') disabled += 1;
    }
    return { active, pending, disabled };
  }, [users]);

  async function handleDisable() {
    if (!disableTarget) return;
    setModalBusy(true);
    try {
      const res = await apiRequest<AdminUserActionResponse>(
        `/admin/users/${disableTarget.id}/disable`,
        { method: 'PATCH' }
      );
      showToast(res.message, 'success');
      setDisableTarget(null);
      await loadUsers();
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Failed to disable user.', 'error');
    } finally {
      setModalBusy(false);
    }
  }

  async function handleEnable(target: AdminUser) {
    try {
      const res = await apiRequest<AdminUserActionResponse>(
        `/admin/users/${target.id}/enable`,
        { method: 'PATCH' }
      );
      showToast(res.message, 'success');
      await loadUsers();
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Failed to enable user.', 'error');
    }
  }

  async function handleRoleSave() {
    if (!roleTarget) return;
    setModalBusy(true);
    try {
      const res = await apiRequest<RoleUpdateResponse>(
        `/admin/users/${roleTarget.id}/role`,
        {
          method: 'PATCH',
          body: { role: nextRole },
        }
      );
      showToast(
        `${roleTarget.full_name} changed from ${res.previous_role} to ${res.new_role}.`,
        'success'
      );
      setRoleTarget(null);
      await loadUsers();
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Failed to update role.', 'error');
    } finally {
      setModalBusy(false);
    }
  }

  async function handleSendResetLink(target: AdminUser) {
    try {
      await apiRequest<{ message: string }>('/auth/password/forgot/link', {
        method: 'POST',
        body: { email: target.email },
      });
      showToast(`Password reset link sent to ${target.email}.`, 'success');
    } catch (err) {
      showToast(
        err instanceof ApiError ? err.detail : 'Failed to send reset link.',
        'error'
      );
    }
  }

  async function handleResendInvite() {
    if (!resendTarget) return;
    const cachedId = inviteMetaMap[resendTarget.id]?.invitationId || manualInviteId.trim();
    if (!cachedId) {
      showToast('Enter the invitation UUID to resend.', 'error');
      return;
    }
    setModalBusy(true);
    try {
      const res = await apiRequest<InvitationCreateResponse>(
        `/admin/users/invitations/${cachedId}/regenerate`,
        {
          method: 'POST',
          body: { expiry_hours: resendExpiry },
        }
      );
      saveInviteMeta({
        invitationId: res.invitation_id,
        userId: resendTarget.id,
        email: resendTarget.email,
        fullName: resendTarget.full_name,
        role: resendTarget.role,
        expiryHours: res.expires_in_hours,
        createdAt: addHoursIso(0),
      });
      showToast('Fresh invite link sent; old link stopped working.', 'success');
      setResendTarget(null);
      setManualInviteId('');
      await loadUsers();
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Failed to resend invite.', 'error');
    } finally {
      setModalBusy(false);
    }
  }

  async function handleRevokeInvite() {
    if (!revokeTarget) return;
    const cachedId = inviteMetaMap[revokeTarget.id]?.invitationId || manualInviteId.trim();
    if (!cachedId) {
      showToast('Enter the invitation UUID to revoke.', 'error');
      return;
    }
    setModalBusy(true);
    try {
      await apiRequest(`/admin/users/invitations/${cachedId}/revoke`, {
        method: 'POST',
      });
      saveInviteMeta({
        invitationId: cachedId,
        userId: revokeTarget.id,
        email: revokeTarget.email,
        fullName: revokeTarget.full_name,
        role: revokeTarget.role,
        expiryHours: 24,
        createdAt: new Date().toISOString(),
        revoked: true,
      });
      showToast('Invitation revoked.', 'success');
      setRevokeTarget(null);
      setManualInviteId('');
      await loadUsers();
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Failed to revoke invite.', 'error');
    } finally {
      setModalBusy(false);
    }
  }

  const roleTabs = [
    { value: '', label: 'All' },
    { value: 'COORDINATOR', label: 'Coordinators' },
    { value: 'MEMBER', label: 'Members' },
    { value: 'VIEWER', label: 'Viewers' },
    { value: 'ADMIN', label: 'Admins' },
  ];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Users</h1>
          <p className="mt-1 text-sm text-slate-500">
            Invite teammates, manage roles, resend or revoke invites, and disable accounts.
          </p>
        </div>
        <Link to="/admin/users/invite" className="snip-btn-primary">
          <Plus className="h-4 w-4" />
          Invite user
        </Link>
      </div>

      {/* Summary cards matching PDF p3 */}
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        <div className="snip-card p-4">
          <div className="text-xs font-medium text-slate-500">Total matching</div>
          <div className="mt-1 text-2xl font-bold text-slate-900">{total}</div>
        </div>
        <div className="snip-card p-4">
          <div className="text-xs font-medium text-emerald-700">Active (page)</div>
          <div className="mt-1 text-2xl font-bold text-slate-900">{counts.active}</div>
        </div>
        <div className="snip-card p-4">
          <div className="text-xs font-medium text-indigo-700">Invite sent (page)</div>
          <div className="mt-1 text-2xl font-bold text-slate-900">{counts.pending}</div>
        </div>
        <div className="snip-card p-4">
          <div className="text-xs font-medium text-slate-500">Disabled (page)</div>
          <div className="mt-1 text-2xl font-bold text-slate-900">{counts.disabled}</div>
        </div>
      </div>

      {/* Filters bar */}
      <div className="snip-card p-4">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex flex-wrap gap-1.5">
            {roleTabs.map((tab) => (
              <button
                key={tab.label}
                type="button"
                onClick={() => {
                  setOffset(0);
                  setRoleFilter(tab.value);
                }}
                className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                  roleFilter === tab.value
                    ? 'bg-indigo-600 text-white'
                    : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <select
              value={statusFilter}
              onChange={(e) => {
                setOffset(0);
                setStatusFilter(e.target.value);
              }}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 focus:border-indigo-600 focus:outline-none"
            >
              <option value="">All statuses</option>
              <option value="ACTIVE">Active</option>
              <option value="PENDING">Pending invite</option>
              <option value="DISABLED">Disabled</option>
            </select>

            <div className="relative flex-1 sm:w-64 sm:flex-none">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input
                type="text"
                value={search}
                onChange={(e) => {
                  setOffset(0);
                  setSearch(e.target.value);
                }}
                placeholder="Search name or email"
                className="snip-input py-2 pl-9 text-xs"
              />
            </div>
          </div>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          {error}
        </div>
      )}

      {/* Users Table */}
      <div className="snip-card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
            <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wider text-slate-500">
              <tr>
                <th className="px-5 py-3.5">User</th>
                <th className="px-4 py-3.5">Role</th>
                <th className="px-4 py-3.5">Status</th>
                <th className="px-4 py-3.5">Last sign-in</th>
                <th className="px-5 py-3.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {loading ? (
                <tr>
                  <td colSpan={5} className="px-5 py-10 text-center text-slate-400">
                    Loading users...
                  </td>
                </tr>
              ) : users.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-5 py-10 text-center text-slate-500">
                    No users match the selected filters.
                  </td>
                </tr>
              ) : (
                users.map((u) => {
                  const meta = inviteMetaMap[u.id];
                  const isSelf = currentUser?.user_id === u.id;
                  return (
                    <tr key={u.id} className="hover:bg-slate-50/70">
                      <td className="px-5 py-3.5">
                        <div className="font-medium text-slate-900">
                          {u.full_name}
                          {isSelf && (
                            <span className="ml-2 rounded bg-indigo-50 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-700">
                              you
                            </span>
                          )}
                        </div>
                        <div className="text-xs text-slate-500">{u.email}</div>
                      </td>
                      <td className="px-4 py-3.5">
                        <RoleBadge role={u.role} />
                      </td>
                      <td className="px-4 py-3.5">
                        <StatusBadge
                          status={u.status}
                          revoked={meta?.revoked}
                          expired={meta?.expired}
                        />
                      </td>
                      <td className="px-4 py-3.5 text-xs text-slate-500">
                        {formatRelativeTime(u.last_login_at)}
                      </td>
                      <td className="px-5 py-3.5 text-right">
                        <div className="inline-flex flex-wrap justify-end gap-1.5">
                          <button
                            type="button"
                            onClick={() => {
                              setRoleTarget(u);
                              setNextRole(u.role);
                            }}
                            className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                          >
                            <UserCog className="h-3.5 w-3.5" />
                            Role
                          </button>

                          {u.status === 'ACTIVE' && (
                            <button
                              type="button"
                              onClick={() => handleSendResetLink(u)}
                              className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                            >
                              <KeyRound className="h-3.5 w-3.5" />
                              Send reset link
                            </button>
                          )}

                          {u.status === 'PENDING' && (
                            <>
                              <button
                                type="button"
                                onClick={() => {
                                  setResendTarget(u);
                                  setManualInviteId(meta?.invitationId || '');
                                }}
                                className="inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-indigo-50/50 px-2.5 py-1 text-xs font-medium text-indigo-700 hover:bg-indigo-50"
                              >
                                <RefreshCw className="h-3.5 w-3.5" />
                                Resend
                              </button>
                              <button
                                type="button"
                                onClick={() => {
                                  setRevokeTarget(u);
                                  setManualInviteId(meta?.invitationId || '');
                                }}
                                className="inline-flex items-center gap-1 rounded-md border border-rose-200 px-2.5 py-1 text-xs font-medium text-rose-700 hover:bg-rose-50"
                              >
                                <Ban className="h-3.5 w-3.5" />
                                Revoke
                              </button>
                            </>
                          )}

                          {u.status !== 'DISABLED' ? (
                            !isSelf && (
                              <button
                                type="button"
                                onClick={() => setDisableTarget(u)}
                                className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-rose-700 hover:bg-rose-50"
                              >
                                Disable
                              </button>
                            )
                          ) : (
                            <button
                              type="button"
                              onClick={() => handleEnable(u)}
                              className="inline-flex items-center gap-1 rounded-md border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700 hover:bg-emerald-100"
                            >
                              <UserCheck className="h-3.5 w-3.5" />
                              Enable
                            </button>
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

        {/* Pagination */}
        {total > PAGE_SIZE && (
          <div className="flex items-center justify-between border-t border-slate-200 bg-slate-50 px-5 py-3 text-xs text-slate-600">
            <span>
              Showing {offset + 1}–{Math.min(offset + users.length, total)} of {total}
            </span>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={offset === 0}
                onClick={() => setOffset((o) => Math.max(0, o - PAGE_SIZE))}
                className="inline-flex items-center gap-1 rounded-md border border-slate-300 bg-white px-2.5 py-1 font-medium disabled:opacity-40"
              >
                <ChevronLeft className="h-3.5 w-3.5" />
                Prev
              </button>
              <button
                type="button"
                disabled={offset + PAGE_SIZE >= total}
                onClick={() => setOffset((o) => o + PAGE_SIZE)}
                className="inline-flex items-center gap-1 rounded-md border border-slate-300 bg-white px-2.5 py-1 font-medium disabled:opacity-40"
              >
                Next
                <ChevronRight className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Legend cards matching PDF p3 */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <div className="snip-card p-4">
          <div className="text-xs font-semibold text-slate-900">Resend</div>
          <p className="mt-1 text-xs text-slate-500">
            Creates a fresh single-use invite link and immediately invalidates any older invite link sent to that user.
          </p>
        </div>
        <div className="snip-card p-4">
          <div className="text-xs font-semibold text-slate-900">Revoke</div>
          <p className="mt-1 text-xs text-slate-500">
            Cancels an unopened invite immediately so the link shows a cancelled notice if opened.
          </p>
        </div>
        <div className="snip-card p-4">
          <div className="text-xs font-semibold text-slate-900">Send reset link</div>
          <p className="mt-1 text-xs text-slate-500">
            Emails a 15-minute one-time password reset link to an active user and revokes sessions upon completion.
          </p>
        </div>
      </div>

      {/* Disable user modal matching PDF p8 */}
      <Modal
        open={Boolean(disableTarget)}
        onClose={() => setDisableTarget(null)}
        title={`Disable ${disableTarget?.full_name || 'user'}?`}
        subtitle={disableTarget?.email}
      >
        <div className="space-y-4">
          <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-xs text-rose-900">
            <div className="flex items-center gap-1.5 font-semibold">
              <ShieldAlert className="h-4 w-4 text-rose-600" />
              What happens immediately
            </div>
            <ul className="mt-2 list-disc space-y-1 pl-4">
              <li>Signed out on every device; all sessions & refresh tokens revoked.</li>
              <li>Any outstanding invitations are revoked automatically.</li>
              <li>Their existing short links stay live and keep redirecting.</li>
              <li>If you re-enable them later, they keep their role and password.</li>
            </ul>
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setDisableTarget(null)}
              className="snip-btn-secondary"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={handleDisable}
              disabled={modalBusy}
              className="snip-btn-danger"
            >
              {modalBusy ? 'Disabling...' : 'Disable user'}
            </button>
          </div>
        </div>
      </Modal>

      {/* Change role modal */}
      <Modal
        open={Boolean(roleTarget)}
        onClose={() => setRoleTarget(null)}
        title={`Change role for ${roleTarget?.full_name || 'user'}`}
        subtitle={roleTarget?.email}
      >
        <div className="space-y-4">
          <div>
            <label className="mb-1.5 block text-sm font-medium text-slate-700">
              Company role
            </label>
            <select
              value={nextRole}
              onChange={(e) => setNextRole(e.target.value as UserRole)}
              className="snip-input"
            >
              <option value="ADMIN">Admin</option>
              <option value="COORDINATOR">Coordinator</option>
              <option value="MEMBER">Member</option>
              <option value="VIEWER">Viewer</option>
            </select>
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setRoleTarget(null)}
              className="snip-btn-secondary"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={handleRoleSave}
              disabled={modalBusy || nextRole === roleTarget?.role}
              className="snip-btn-primary"
            >
              {modalBusy ? 'Saving...' : 'Update role'}
            </button>
          </div>
        </div>
      </Modal>

      {/* Resend invite modal */}
      <Modal
        open={Boolean(resendTarget)}
        onClose={() => setResendTarget(null)}
        title={`Resend invite to ${resendTarget?.full_name || ''}`}
        subtitle="Older invite links stop working immediately. Up to 5 resends per person per day."
      >
        <div className="space-y-4">
          {!inviteMetaMap[resendTarget?.id || '']?.invitationId && (
            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-700">
                Invitation ID (from invite creation response)
              </label>
              <input
                type="text"
                value={manualInviteId}
                onChange={(e) => setManualInviteId(e.target.value)}
                placeholder="Paste invitation UUID"
                className="snip-input font-mono text-xs"
              />
            </div>
          )}

          <div>
            <label className="mb-2 block text-sm font-medium text-slate-700">
              Expires after
            </label>
            <div className="grid grid-cols-3 gap-2">
              {([24, 48, 168] as InviteExpiryHours[]).map((hrs) => (
                <button
                  key={hrs}
                  type="button"
                  onClick={() => setResendExpiry(hrs)}
                  className={`rounded-lg border px-3 py-2 text-sm font-medium ${
                    resendExpiry === hrs
                      ? 'border-indigo-600 bg-indigo-50 text-indigo-700'
                      : 'border-slate-200 text-slate-700'
                  }`}
                >
                  {hrs === 168 ? '7 days' : `${hrs} hours`}
                </button>
              ))}
            </div>
          </div>

          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setResendTarget(null)}
              className="snip-btn-secondary"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={handleResendInvite}
              disabled={modalBusy}
              className="snip-btn-primary"
            >
              {modalBusy ? 'Sending...' : 'Resend invite'}
            </button>
          </div>
        </div>
      </Modal>

      {/* Revoke invite modal */}
      <Modal
        open={Boolean(revokeTarget)}
        onClose={() => setRevokeTarget(null)}
        title={`Revoke invite for ${revokeTarget?.full_name || ''}?`}
        subtitle="The link stops working immediately and shows a cancelled notice."
      >
        <div className="space-y-4">
          {!inviteMetaMap[revokeTarget?.id || '']?.invitationId && (
            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-700">
                Invitation ID
              </label>
              <input
                type="text"
                value={manualInviteId}
                onChange={(e) => setManualInviteId(e.target.value)}
                placeholder="Paste invitation UUID"
                className="snip-input font-mono text-xs"
              />
            </div>
          )}
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setRevokeTarget(null)}
              className="snip-btn-secondary"
            >
              Keep invite
            </button>
            <button
              type="button"
              onClick={handleRevokeInvite}
              disabled={modalBusy}
              className="snip-btn-danger"
            >
              {modalBusy ? 'Revoking...' : 'Revoke invite'}
            </button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
