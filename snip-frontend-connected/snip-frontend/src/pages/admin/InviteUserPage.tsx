import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  ArrowLeft,
  Check,
  Clock,
  Eye,
  Mail,
  RefreshCw,
  Send,
  Shield,
  Trash2,
} from 'lucide-react';
import { apiRequest, ApiError } from '../../api/client';
import { RoleBadge } from '../../components/Badges';
import { Modal } from '../../components/Modal';
import { useToast } from '../../components/Toast';
import { saveInviteMeta, upsertKnownUsers, useAuth } from '../../context/AuthContext';
import type {
  InvitationCreateResponse,
  InviteExpiryHours,
  UserRole,
} from '../../types/api';
import { addHoursIso, formatDateTime } from '../../utils/format';
import { extractDomain } from '../../utils/password';

type InvitableRole = Extract<UserRole, 'COORDINATOR' | 'MEMBER' | 'VIEWER'>;

const ROLE_CARDS: Array<{
  role: InvitableRole;
  title: string;
  desc: string;
}> = [
  {
    role: 'COORDINATOR',
    title: 'Coordinator',
    desc: 'Creates and manages workspaces, adds Members & Viewers, creates 1–3 char aliases, and edits/shares workspace links.',
  },
  {
    role: 'MEMBER',
    title: 'Member',
    desc: 'Creates and edits own links (4+ char custom aliases), shares own links with Viewers, and views workspace links.',
  },
  {
    role: 'VIEWER',
    title: 'Viewer',
    desc: 'Read-only access to assigned workspaces and individually shared links, including QR code downloads.',
  },
];

const EXPIRY_OPTIONS: Array<{ hours: InviteExpiryHours; label: string }> = [
  { hours: 24, label: '24 hours' },
  { hours: 48, label: '48 hours' },
  { hours: 168, label: '7 days' },
];

export function InviteUserPage() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const { showToast } = useToast();

  const domain = user ? extractDomain(user.email) : 'company.com';

  const [fullName, setFullName] = useState('');
  const [localPartOrEmail, setLocalPartOrEmail] = useState('');
  const [role, setRole] = useState<InvitableRole>('MEMBER');
  const [expiryHours, setExpiryHours] = useState<InviteExpiryHours>(24);

  const [previewOpen, setPreviewOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [created, setCreated] = useState<
    (InvitationCreateResponse & { fullName: string; expiresAt: string }) | null
  >(null);
  const [revoked, setRevoked] = useState(false);
  const [resendModalOpen, setResendModalOpen] = useState(false);
  const [resendExpiry, setResendExpiry] = useState<InviteExpiryHours>(24);
  const [actionBusy, setActionBusy] = useState(false);

  const resolvedEmail = localPartOrEmail.includes('@')
    ? localPartOrEmail.trim().toLowerCase()
    : localPartOrEmail.trim()
    ? `${localPartOrEmail.trim().toLowerCase()}@${domain}`
    : '';

  async function handleSendInvite(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (!resolvedEmail || !resolvedEmail.includes('@')) {
      setError('Enter a valid company work email address.');
      return;
    }

    setSubmitting(true);
    try {
      const res = await apiRequest<InvitationCreateResponse>('/admin/users/invite', {
        method: 'POST',
        body: {
          full_name: fullName.trim(),
          email: resolvedEmail,
          role,
          expiry_hours: expiryHours,
        },
      });
      const expiresAt = addHoursIso(res.expires_in_hours);
      saveInviteMeta({
        invitationId: res.invitation_id,
        userId: res.user_id,
        email: res.email,
        fullName: fullName.trim(),
        role: res.role,
        expiryHours: res.expires_in_hours,
        createdAt: new Date().toISOString(),
      });
      if (user) {
        upsertKnownUsers(user.tenant_id, [
          {
            id: res.user_id,
            full_name: fullName.trim(),
            email: res.email,
            role: res.role,
          },
        ]);
      }
      setCreated({
        ...res,
        fullName: fullName.trim(),
        expiresAt,
      });
      setRevoked(false);
      showToast('Invitation email sent.', 'success');
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Unable to send invitation.');
    } finally {
      setSubmitting(false);
    }
  }

  async function handleResend() {
    if (!created) return;
    setActionBusy(true);
    try {
      const res = await apiRequest<InvitationCreateResponse>(
        `/admin/users/invitations/${created.invitation_id}/regenerate`,
        {
          method: 'POST',
          body: { expiry_hours: resendExpiry },
        }
      );
      const expiresAt = addHoursIso(res.expires_in_hours);
      saveInviteMeta({
        invitationId: res.invitation_id,
        userId: res.user_id,
        email: res.email,
        fullName: created.fullName,
        role: res.role,
        expiryHours: res.expires_in_hours,
        createdAt: new Date().toISOString(),
      });
      setCreated({
        ...res,
        fullName: created.fullName,
        expiresAt,
      });
      setRevoked(false);
      setResendModalOpen(false);
      showToast('A fresh invite link was sent and the previous link stopped working.', 'success');
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Unable to resend invite.', 'error');
    } finally {
      setActionBusy(false);
    }
  }

  async function handleRevoke() {
    if (!created) return;
    setActionBusy(true);
    try {
      await apiRequest(`/admin/users/invitations/${created.invitation_id}/revoke`, {
        method: 'POST',
      });
      saveInviteMeta({
        invitationId: created.invitation_id,
        userId: created.user_id,
        email: created.email,
        fullName: created.fullName,
        role: created.role,
        expiryHours: created.expires_in_hours,
        createdAt: new Date().toISOString(),
        revoked: true,
      });
      setRevoked(true);
      showToast('Invitation revoked.', 'success');
    } catch (err) {
      showToast(err instanceof ApiError ? err.detail : 'Unable to revoke invite.', 'error');
    } finally {
      setActionBusy(false);
    }
  }

  function resetForAnother() {
    setCreated(null);
    setRevoked(false);
    setFullName('');
    setLocalPartOrEmail('');
    setRole('MEMBER');
    setExpiryHours(24);
    setError(null);
  }

  if (created) {
    return (
      <div className="mx-auto max-w-2xl space-y-6">
        <Link
          to="/admin/users"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-600 hover:text-slate-900"
        >
          <ArrowLeft className="h-4 w-4" />
          Users
        </Link>

        <div className="snip-card p-6 sm:p-8">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="flex items-center gap-3">
              <div
                className={`flex h-11 w-11 items-center justify-center rounded-xl ${
                  revoked
                    ? 'bg-rose-50 text-rose-600'
                    : 'bg-emerald-50 text-emerald-600'
                }`}
              >
                <Mail className="h-5 w-5" />
              </div>
              <div>
                <h1 className="text-xl font-bold text-slate-900">
                  {revoked ? 'Invitation revoked' : 'Invite sent'}
                </h1>
                <p className="text-sm text-slate-500">
                  {created.fullName} · {created.email}
                </p>
              </div>
            </div>
            <RoleBadge role={created.role} />
          </div>

          <div className="mt-6 grid grid-cols-1 gap-4 rounded-xl border border-slate-200 bg-slate-50 p-4 sm:grid-cols-3">
            <div>
              <div className="text-xs font-medium text-slate-500">Status</div>
              <div className="mt-1 text-sm font-semibold text-slate-900">
                {revoked ? 'Revoked' : 'Invite sent'}
              </div>
            </div>
            <div>
              <div className="text-xs font-medium text-slate-500">Link expires</div>
              <div className="mt-1 text-sm font-semibold text-slate-900">
                {revoked ? 'Immediately' : formatDateTime(created.expiresAt)}
              </div>
            </div>
            <div>
              <div className="text-xs font-medium text-slate-500">Uses left</div>
              <div className="mt-1 text-sm font-semibold text-slate-900">
                {revoked ? '0 of 1' : '1 of 1'}
              </div>
            </div>
          </div>

          {/* Invite timeline matching PDF p5 */}
          <div className="mt-6">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Invite timeline
            </h2>
            <ol className="mt-3 space-y-3">
              <li className="flex items-center gap-3 text-sm">
                <span className="flex h-6 w-6 items-center justify-center rounded-full bg-emerald-100 text-emerald-700">
                  <Check className="h-3.5 w-3.5" />
                </span>
                <span className="font-medium text-slate-900">Invite created</span>
                <span className="text-xs text-slate-500">Recorded in audit log</span>
              </li>
              <li className="flex items-center gap-3 text-sm">
                <span className="flex h-6 w-6 items-center justify-center rounded-full bg-emerald-100 text-emerald-700">
                  <Check className="h-3.5 w-3.5" />
                </span>
                <span className="font-medium text-slate-900">Email delivered</span>
                <span className="text-xs text-slate-500">To {created.email}</span>
              </li>
              <li className="flex items-center gap-3 text-sm">
                <span
                  className={`flex h-6 w-6 items-center justify-center rounded-full ${
                    revoked
                      ? 'bg-rose-100 text-rose-700'
                      : 'bg-indigo-100 text-indigo-700'
                  }`}
                >
                  <Clock className="h-3.5 w-3.5" />
                </span>
                <span className="font-medium text-slate-900">
                  {revoked ? 'Cancelled before opening' : 'Waiting to open link'}
                </span>
              </li>
            </ol>
          </div>

          <div className="mt-6 rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs text-slate-600">
            For security, the invite magic link is never shown in the Admin console so admins cannot impersonate users.
          </div>

          <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-5">
            <div className="flex flex-wrap gap-2">
              {!revoked && (
                <>
                  <button
                    type="button"
                    onClick={() => setResendModalOpen(true)}
                    disabled={actionBusy}
                    className="snip-btn-secondary"
                  >
                    <RefreshCw className="h-4 w-4" />
                    Resend
                  </button>
                  <button
                    type="button"
                    onClick={handleRevoke}
                    disabled={actionBusy}
                    className="snip-btn-secondary text-rose-700 hover:bg-rose-50"
                  >
                    <Trash2 className="h-4 w-4" />
                    Revoke
                  </button>
                </>
              )}
            </div>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={resetForAnother}
                className="snip-btn-secondary"
              >
                Invite another
              </button>
              <button
                type="button"
                onClick={() => navigate('/admin/users')}
                className="snip-btn-primary"
              >
                Done
              </button>
            </div>
          </div>
        </div>

        <Modal
          open={resendModalOpen}
          onClose={() => setResendModalOpen(false)}
          title="Resend invite"
          subtitle="Sending a fresh link immediately cancels the previous one."
        >
          <div className="space-y-4">
            <div>
              <label className="mb-2 block text-sm font-medium text-slate-700">
                New link expires after
              </label>
              <div className="grid grid-cols-3 gap-2">
                {EXPIRY_OPTIONS.map((opt) => (
                  <button
                    key={opt.hours}
                    type="button"
                    onClick={() => setResendExpiry(opt.hours)}
                    className={`rounded-lg border px-3 py-2 text-sm font-medium transition ${
                      resendExpiry === opt.hours
                        ? 'border-indigo-600 bg-indigo-50 text-indigo-700'
                        : 'border-slate-200 text-slate-700 hover:bg-slate-50'
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setResendModalOpen(false)}
                className="snip-btn-secondary"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleResend}
                disabled={actionBusy}
                className="snip-btn-primary"
              >
                {actionBusy ? 'Sending...' : 'Resend invite'}
              </button>
            </div>
          </div>
        </Modal>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <Link
          to="/admin/users"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-600 hover:text-slate-900"
        >
          <ArrowLeft className="h-4 w-4" />
          Users
        </Link>
        <h1 className="mt-2 text-2xl font-bold tracking-tight text-slate-900">
          Invite user
        </h1>
        <p className="mt-1 text-sm text-slate-500">
          Send a single-use magic invite link to an @{domain} teammate.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <form onSubmit={handleSendInvite} className="snip-card space-y-6 p-6 lg:col-span-2">
          {error && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
              {error}
            </div>
          )}

          {/* 1 · Who */}
          <section className="space-y-4">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-indigo-600">
              1 · Who
            </h2>
            <div>
              <label className="mb-1.5 block text-sm font-medium text-slate-700">
                Full name
              </label>
              <input
                type="text"
                required
                minLength={2}
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="Meena Subramanian"
                className="snip-input"
              />
            </div>

            <div>
              <label className="mb-1.5 block text-sm font-medium text-slate-700">
                Work email
              </label>
              <div className="flex items-center overflow-hidden rounded-lg border border-slate-300 focus-within:border-indigo-600 focus-within:ring-2 focus-within:ring-indigo-600/20">
                <input
                  type="text"
                  required
                  value={localPartOrEmail}
                  onChange={(e) => setLocalPartOrEmail(e.target.value)}
                  placeholder="meena"
                  className="w-full px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none"
                />
                {!localPartOrEmail.includes('@') && (
                  <span className="border-l border-slate-200 bg-slate-50 px-3 py-2.5 text-sm text-slate-500">
                    @{domain}
                  </span>
                )}
              </div>
              <p className="mt-1 text-xs text-slate-500">
                Must match your company domain (@{domain}).
              </p>
            </div>
          </section>

          {/* 2 · Role */}
          <section className="space-y-3 border-t border-slate-100 pt-5">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-indigo-600">
              2 · Role
            </h2>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              {ROLE_CARDS.map((card) => {
                const selected = role === card.role;
                return (
                  <button
                    key={card.role}
                    type="button"
                    onClick={() => setRole(card.role)}
                    className={`rounded-xl border p-4 text-left transition ${
                      selected
                        ? 'border-indigo-600 bg-indigo-50/70 ring-2 ring-indigo-600/20'
                        : 'border-slate-200 hover:border-slate-300 hover:bg-slate-50'
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="text-sm font-semibold text-slate-900">
                        {card.title}
                      </span>
                      <span
                        className={`h-4 w-4 rounded-full border ${
                          selected
                            ? 'border-4 border-indigo-600 bg-white'
                            : 'border-slate-300'
                        }`}
                      />
                    </div>
                    <p className="mt-2 text-xs leading-relaxed text-slate-600">
                      {card.desc}
                    </p>
                  </button>
                );
              })}
            </div>
          </section>

          {/* 3 · Invite link */}
          <section className="space-y-3 border-t border-slate-100 pt-5">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-indigo-600">
              3 · Invite link expiry
            </h2>
            <div className="grid grid-cols-3 gap-3">
              {EXPIRY_OPTIONS.map((opt) => (
                <button
                  key={opt.hours}
                  type="button"
                  onClick={() => setExpiryHours(opt.hours)}
                  className={`rounded-lg border px-3 py-2.5 text-sm font-medium transition ${
                    expiryHours === opt.hours
                      ? 'border-indigo-600 bg-indigo-50 text-indigo-700'
                      : 'border-slate-200 text-slate-700 hover:bg-slate-50'
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </section>

          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-5">
            <Link to="/admin/users" className="snip-btn-secondary">
              Cancel
            </Link>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => setPreviewOpen(true)}
                className="snip-btn-secondary"
              >
                <Eye className="h-4 w-4" />
                Preview email
              </button>
              <button type="submit" disabled={submitting} className="snip-btn-primary">
                <Send className="h-4 w-4" />
                {submitting ? 'Sending...' : 'Send invite'}
              </button>
            </div>
          </div>
        </form>

        {/* What happens next sidebar matching PDF p4 */}
        <aside className="snip-card h-fit space-y-4 p-5">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
            <Shield className="h-4 w-4 text-indigo-600" />
            What happens next
          </div>
          <ol className="space-y-3 text-xs leading-relaxed text-slate-600">
            <li className="flex gap-2.5">
              <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-indigo-50 font-semibold text-indigo-700">
                1
              </span>
              <span>
                Snip emails a single-use magic invite link valid for{' '}
                <strong>
                  {EXPIRY_OPTIONS.find((o) => o.hours === expiryHours)?.label}
                </strong>
                .
              </span>
            </li>
            <li className="flex gap-2.5">
              <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-indigo-50 font-semibold text-indigo-700">
                2
              </span>
              <span>
                Opening the link verifies their work email automatically and asks them to choose a strong password.
              </span>
            </li>
            <li className="flex gap-2.5">
              <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-indigo-50 font-semibold text-indigo-700">
                3
              </span>
              <span>
                Once set, their account becomes <strong>Active</strong> and the invite link stops working forever.
              </span>
            </li>
          </ol>
        </aside>
      </div>

      <Modal
        open={previewOpen}
        onClose={() => setPreviewOpen(false)}
        title="Invitation email preview"
        subtitle="Preview of the message delivered via SMTP."
      >
        <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-700">
          <div className="text-xs text-slate-500">
            <strong>To:</strong> {resolvedEmail || `teammate@${domain}`}
            <br />
            <strong>Subject:</strong> Your SNIP secure link
          </div>
          <hr className="border-slate-200" />
          <div className="space-y-2 whitespace-pre-line font-sans text-xs leading-relaxed text-slate-700">
            {`Hello,\n\nUse the following secure link:\n\nhttps://snip.example/accept-invitation?token=<single-use-token>\n\nPurpose: USER_INVITATION\n\nThis link is valid for ${
              EXPIRY_OPTIONS.find((o) => o.hours === expiryHours)?.label
            } and can only be used once.\n\nRegards,\nSNIP Security Team`}
          </div>
        </div>
      </Modal>
    </div>
  );
}
