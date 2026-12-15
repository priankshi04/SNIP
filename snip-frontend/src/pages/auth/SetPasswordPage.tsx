import { useMemo, useState } from 'react';
import { Link, Navigate, useNavigate } from 'react-router-dom';
import { ArrowRight, Lock } from 'lucide-react';
import { apiRequest, ApiError } from '../../api/client';
import { PasswordChecklist } from '../../components/PasswordChecklist';
import { SnipLogo } from '../../components/SnipLogo';
import { useAuth } from '../../context/AuthContext';
import type { SessionTokenResponse } from '../../types/api';
import { evaluatePassword } from '../../utils/password';

export function SetPasswordPage() {
  const navigate = useNavigate();
  const { setupToken, completeSessionLogin } = useAuth();

  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const check = useMemo(() => evaluatePassword(newPassword), [newPassword]);

  if (!setupToken) {
    return <Navigate to="/login" replace />;
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (!check.isValid) {
      setError('Password must meet all security requirements.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setError('Passwords do not match.');
      return;
    }

    setLoading(true);
    try {
      const res = await apiRequest<SessionTokenResponse>('/auth/set-password', {
        method: 'POST',
        tokenOverride: setupToken || undefined,
        body: {
          new_password: newPassword,
          confirm_password: confirmPassword,
        },
      });
      const me = await completeSessionLogin(res);
      navigate(
        me.role === 'ADMIN'
          ? '/admin/users'
          : me.role === 'MEMBER'
          ? '/home'
          : '/workspaces',
        { replace: true, state: { justJoined: true } }
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to set permanent password.');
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
        <div className="inline-flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600">
          <Lock className="h-5 w-5" />
        </div>
        <h1 className="mt-4 text-xl font-bold text-slate-900">
          Set your permanent password
        </h1>
        <p className="mt-1 text-sm text-slate-500">
          Your temporary password worked. Choose a strong personal password to finish activating your account.
        </p>

        {error && (
          <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-800">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="mt-6 space-y-4">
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
            {loading ? 'Saving...' : 'Save password & continue'}
            <ArrowRight className="h-4 w-4" />
          </button>
        </form>

        <div className="mt-5 text-center text-xs text-slate-500">
          <Link to="/login" className="hover:text-slate-800">
            ← Back to sign in
          </Link>
        </div>
      </div>
    </div>
  );
}
