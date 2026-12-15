import { useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { AlertTriangle, ArrowRight, CheckCircle2, Lock } from 'lucide-react';
import { apiRequest, ApiError } from '../../api/client';
import { PasswordChecklist } from '../../components/PasswordChecklist';
import { SnipLogo } from '../../components/SnipLogo';
import { evaluatePassword } from '../../utils/password';

export function ResetPasswordPage() {
  const [searchParams] = useSearchParams();
  const token = searchParams.get('token') || '';

  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  const check = useMemo(() => evaluatePassword(newPassword), [newPassword]);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);

    if (!check.isValid) {
      setError('Password must meet all requirements.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setError('Passwords do not match.');
      return;
    }

    setLoading(true);
    try {
      await apiRequest<{ message: string }>('/auth/password/reset/link/verify', {
        method: 'POST',
        auth: false,
        body: {
          token,
          new_password: newPassword,
        },
      });
      setDone(true);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.detail
          : 'This reset link is invalid, expired, or has already been used.'
      );
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-slate-50 px-4 py-10">
      <div className="mb-6">
        <SnipLogo />
      </div>

      <div className="snip-card w-full max-w-md p-6 sm:p-8">
        {!token || token.length < 20 ? (
          <div className="text-center">
            <div className="mx-auto inline-flex h-12 w-12 items-center justify-center rounded-full bg-amber-50 text-amber-600">
              <AlertTriangle className="h-6 w-6" />
            </div>
            <h1 className="mt-4 text-xl font-bold text-slate-900">
              Invalid reset link
            </h1>
            <p className="mt-2 text-sm text-slate-600">
              This password reset link is incomplete or invalid. Request a new link from the forgot password page.
            </p>
            <Link to="/forgot-password" className="snip-btn-primary mt-6 w-full">
              Request a new link
            </Link>
          </div>
        ) : done ? (
          <div className="text-center">
            <div className="mx-auto inline-flex h-12 w-12 items-center justify-center rounded-full bg-emerald-50 text-emerald-600">
              <CheckCircle2 className="h-6 w-6" />
            </div>
            <h1 className="mt-4 text-xl font-bold text-slate-900">
              Password reset complete
            </h1>
            <p className="mt-2 text-sm text-slate-600">
              All previous sessions were signed out. Sign in with your new password.
            </p>
            <Link to="/login" className="snip-btn-primary mt-6 w-full">
              Sign in
              <ArrowRight className="h-4 w-4" />
            </Link>
          </div>
        ) : (
          <>
            <div className="inline-flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600">
              <Lock className="h-5 w-5" />
            </div>
            <h1 className="mt-4 text-xl font-bold text-slate-900">
              Choose a new password
            </h1>
            <p className="mt-1 text-sm text-slate-500">
              Your reset link can only be used once and expires after 15 minutes.
            </p>

            {error && (
              <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-800">
                {error}
              </div>
            )}

            <form onSubmit={handleSubmit} className="mt-5 space-y-4">
              <div>
                <label className="mb-1.5 block text-sm font-medium text-slate-700">
                  New password
                </label>
                <input
                  type="password"
                  required
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  className="snip-input"
                  placeholder="At least 12 characters"
                />
                <div className="mt-3 rounded-lg border border-slate-100 bg-slate-50 p-3">
                  <PasswordChecklist password={newPassword} check={check} />
                </div>
              </div>

              <div>
                <label className="mb-1.5 block text-sm font-medium text-slate-700">
                  Confirm password
                </label>
                <input
                  type="password"
                  required
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  className="snip-input"
                  placeholder="Type it again"
                />
              </div>

              <button type="submit" disabled={loading} className="snip-btn-primary w-full">
                {loading ? 'Updating...' : 'Set new password'}
              </button>
            </form>
          </>
        )}
      </div>
    </div>
  );
}
