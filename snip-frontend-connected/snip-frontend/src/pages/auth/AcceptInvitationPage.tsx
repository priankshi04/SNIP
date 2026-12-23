import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import {
  AlertCircle,
  Ban,
  Check,
  CheckCircle2,
  Clock,
  Loader2,
  ShieldAlert,
} from 'lucide-react';
import { apiRequest, ApiError } from '../../api/client';
import { PasswordChecklist } from '../../components/PasswordChecklist';
import { SnipLogo } from '../../components/SnipLogo';
import { useAuth } from '../../context/AuthContext';
import type {
  InvitationAcceptResponse,
  InvitationVerifyResponse,
} from '../../types/api';
import { evaluatePassword } from '../../utils/password';

type InviteErrorKind = 'expired' | 'revoked' | 'replaced'| 'used' | 'disabled' | 'invalid';

function classifyInviteError(err: ApiError): InviteErrorKind {
  const msg = err.detail.toLowerCase();

  // Every dead link is HTTP 410, so the message says which kind it is.
  if (msg.includes('replaced')) return 'replaced';
  if (msg.includes('revoked') || msg.includes('cancelled')) return 'revoked';
  if (msg.includes('already been used') || msg.includes('awaiting invitation')) {
    return 'used';
  }
  if (msg.includes('expired')) return 'expired';
  if (err.status === 403 || msg.includes('disabled')) return 'disabled';
  if (err.status === 410) return 'expired';

  return 'invalid';
}

export function AcceptInvitationPage() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { completeSessionLogin } = useAuth();

  const token = searchParams.get('token') || '';

  const [verifying, setVerifying] = useState(true);
  const [verified, setVerified] = useState(false);
  const [blockKind, setBlockKind] = useState<InviteErrorKind | null>(null);
  const [blockMessage, setBlockMessage] = useState('');

  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const check = useMemo(() => evaluatePassword(newPassword), [newPassword]);

  useEffect(() => {
    let cancelled = false;

    async function verify() {
      if (!token || token.length < 20) {
        setBlockKind('invalid');
        setBlockMessage('This invitation link is missing or malformed.');
        setVerifying(false);
        return;
      }

      try {
        await apiRequest<InvitationVerifyResponse>('/invitations/verify', {
          method: 'POST',
          auth: false,
          body: { token },
        });
        if (!cancelled) {
          setVerified(true);
          setVerifying(false);
        }
      } catch (err) {
        if (cancelled) return;
        if (err instanceof ApiError) {
          setBlockKind(classifyInviteError(err));
          setBlockMessage(err.detail);
        } else {
          setBlockKind('invalid');
          setBlockMessage('Unable to verify this invitation link.');
        }
        setVerifying(false);
      }
    }

    verify();
    return () => {
      cancelled = true;
    };
  }, [token]);

  async function handleAccept(e: React.FormEvent) {
    e.preventDefault();
    setSubmitError(null);

    if (!check.isValid) {
      setSubmitError('Please satisfy all password requirements.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setSubmitError('Passwords do not match.');
      return;
    }

    setSubmitting(true);
    try {
      const res = await apiRequest<InvitationAcceptResponse>('/invitations/accept', {
        method: 'POST',
        auth: false,
        body: {
          token,
          new_password: newPassword,
        },
      });
      const me = await completeSessionLogin(res);
      const target =
        me.role === 'ADMIN'
          ? '/admin/users'
          : me.role === 'MEMBER'
          ? '/home'
          : '/workspaces';
      navigate(target, { replace: true, state: { justJoined: true } });
    } catch (err) {
      if (err instanceof ApiError && err.status >= 409) {
        setBlockKind(classifyInviteError(err));
        setBlockMessage(err.detail);
      } else {
        setSubmitError(
          err instanceof ApiError ? err.detail : 'Unable to activate account.'
        );
      }
    } finally {
      setSubmitting(false);
    }
  }

  const errorCards: Record<
    InviteErrorKind,
    {
      title: string;
      desc: string;
      ctaLabel: string;
      icon: JSX.Element;
      tone: string;
    }
  > = {
    expired: {
      title: 'This invite has expired',
      desc: 'Invite links stop working after their expiry window. Ask your administrator to send you a fresh invite.',
      ctaLabel: 'Go to sign in',
      icon: <Clock className="h-6 w-6" />,
      tone: 'bg-amber-50 text-amber-600',
    },
    revoked: {
      title: 'This invite was cancelled',
      desc: 'Your administrator cancelled this invitation before it was used. Contact your admin if you still need access.',
      ctaLabel: 'Go to sign in',
      icon: <Ban className="h-6 w-6" />,
      tone: 'bg-rose-50 text-rose-600',
    },
    replaced: {
      title: 'This invite was already replaced',
      desc: 'Your administrator sent a newer invitation. Please use the latest invitation link in your email.',
      ctaLabel: 'Go to sign in',
      icon: <AlertCircle className="h-6 w-6" />,
      tone: 'bg-amber-50 text-amber-600',
    },
    used: {
      title: "You've already joined",
      desc: 'Each invite link works only once. Since your account is already activated, sign in with your email and password.',
      ctaLabel: 'Sign in',
      icon: <CheckCircle2 className="h-6 w-6" />,
      tone: 'bg-emerald-50 text-emerald-600',
    },
    disabled: {
      title: 'Your account is disabled',
      desc: 'This account is currently disabled by an administrator.',
      ctaLabel: 'Back to sign in',
      icon: <ShieldAlert className="h-6 w-6" />,
      tone: 'bg-rose-50 text-rose-600',
    },
    invalid: {
      title: 'Invalid invite link',
      desc: blockMessage || 'We could not validate this invitation link.',
      ctaLabel: 'Go to sign in',
      icon: <AlertCircle className="h-6 w-6" />,
      tone: 'bg-slate-100 text-slate-600',
    },
  };

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-slate-50 px-4 py-10">
      <div className="mb-6">
        <SnipLogo />
      </div>

      <div className="snip-card w-full max-w-md p-6 sm:p-8">
        {verifying ? (
          <div className="flex flex-col items-center py-8 text-center">
            <Loader2 className="h-8 w-8 animate-spin text-indigo-600" />
            <h1 className="mt-4 text-lg font-semibold text-slate-900">
              Checking your invitation...
            </h1>
            <p className="mt-1 text-sm text-slate-500">
              Verifying link validity and email status.
            </p>
          </div>
        ) : blockKind ? (
          <div className="text-center">
            <div
              className={`mx-auto inline-flex h-12 w-12 items-center justify-center rounded-full ${errorCards[blockKind].tone}`}
            >
              {errorCards[blockKind].icon}
            </div>
            <h1 className="mt-4 text-xl font-bold text-slate-900">
              {errorCards[blockKind].title}
            </h1>
            <p className="mt-2 text-sm text-slate-600">
              {errorCards[blockKind].desc}
            </p>
            <Link to="/login" className="snip-btn-primary mt-6 w-full">
              {errorCards[blockKind].ctaLabel}
            </Link>
          </div>
        ) : verified ? (
          <>
            {/* Stepper matching PDF p9: Invite opened -> Set password -> Home */}
            <div className="mb-6 flex items-center justify-between text-xs">
              <div className="flex items-center gap-1.5">
                <span className="flex h-6 w-6 items-center justify-center rounded-full bg-emerald-500 text-white">
                  <Check className="h-3.5 w-3.5" />
                </span>
                <span className="font-medium text-emerald-700">Invite opened</span>
              </div>
              <span className="text-slate-300">→</span>
              <div className="flex items-center gap-1.5">
                <span className="flex h-6 w-6 items-center justify-center rounded-full bg-indigo-600 font-semibold text-white">
                  2
                </span>
                <span className="font-medium text-slate-900">Set password</span>
              </div>
              <span className="text-slate-300">→</span>
              <div className="flex items-center gap-1.5">
                <span className="flex h-6 w-6 items-center justify-center rounded-full bg-slate-100 font-semibold text-slate-500">
                  3
                </span>
                <span className="text-slate-500">Home</span>
              </div>
            </div>

            <div className="mb-4 flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
              <span>Email verified via your invite link.</span>
            </div>

            <h1 className="text-xl font-bold text-slate-900">Set your password</h1>
            <p className="mt-1 text-sm text-slate-500">
              Create your password to finish joining your team on Snip.
            </p>

            {submitError && (
              <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-800">
                {submitError}
              </div>
            )}

            <form onSubmit={handleAccept} className="mt-5 space-y-4">
              <div>
                <label className="mb-1.5 block text-sm font-medium text-slate-700">
                  Create password
                </label>
                <input
                  type="password"
                  required
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder="At least 12 characters"
                  className="snip-input"
                  autoFocus
                />
                <div className="mt-3 rounded-lg border border-slate-100 bg-slate-50 p-3">
                  <PasswordChecklist password={newPassword} check={check} />
                </div>
              </div>

              <div>
                <label className="mb-1.5 block text-sm font-medium text-slate-700">
                  Type it again
                </label>
                <input
                  type="password"
                  required
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder="Confirm password"
                  className="snip-input"
                />
              </div>

              <button
                type="submit"
                disabled={submitting}
                className="snip-btn-primary w-full"
              >
                {submitting ? 'Activating account...' : 'Set password & join Snip'}
              </button>
              <p className="text-center text-xs text-slate-400">
                Once activated, this invite link cannot be opened again.
              </p>
            </form>
          </>
        ) : null}
      </div>
    </div>
  );
}
