import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  ArrowRight,
  Building2,
  KeyRound,
  Lock,
  Mail,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import { API_BASE, apiRequest, ApiError } from '../../api/client';
import { SnipLogo } from '../../components/SnipLogo';
import { useAuth } from '../../context/AuthContext';
import type { LoginResponse, SessionTokenResponse } from '../../types/api';
import { formatCompanyNameFromDomain } from '../../utils/format';
import { extractDomain } from '../../utils/password';

type AuthMode = 'otp' | 'password';

function isPasswordSetupResponse(
  res: LoginResponse
): res is Extract<LoginResponse, { requires_password_setup: true }> {
  return 'requires_password_setup' in res && res.requires_password_setup === true;
}

export function LoginPage({ isAdminPortal = false }: { isAdminPortal?: boolean }) {
  const navigate = useNavigate();
  const { completeSessionLogin, beginPasswordSetup } = useAuth();

  const [mode, setMode] = useState<AuthMode>(isAdminPortal ? 'password' : 'otp');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [otpRequested, setOtpRequested] = useState(false);
  const [otp, setOtp] = useState('');

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [disabledBanner, setDisabledBanner] = useState(false);

  const domain = extractDomain(email);

  function routeAfterLogin(role: string) {
    if (role === 'ADMIN') {
      navigate('/admin/users', { replace: true });
    } else if (role === 'MEMBER') {
      navigate('/home', { replace: true });
    } else {
      navigate('/workspaces', { replace: true });
    }
  }

  async function handlePasswordLogin(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setDisabledBanner(false);
    setLoading(true);
    try {
      const res = await apiRequest<LoginResponse>('/auth/login', {
        method: 'POST',
        auth: false,
        body: {
          email: email.trim().toLowerCase(),
          password,
        },
      });

      if (isPasswordSetupResponse(res)) {
        beginPasswordSetup(res.access_token);
        navigate('/set-password', { replace: true });
        return;
      }

      const me = await completeSessionLogin(res);
      routeAfterLogin(me.role);
    } catch (err) {
      if (err instanceof ApiError && err.status === 403 && /disabled/i.test(err.detail)) {
        setDisabledBanner(true);
      } else {
        setError(err instanceof ApiError ? err.detail : 'Unable to sign in.');
      }
    } finally {
      setLoading(false);
    }
  }

  async function handleRequestOtp(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setDisabledBanner(false);
    setLoading(true);
    try {
      await apiRequest<{ message: string }>('/auth/otp/request', {
        method: 'POST',
        auth: false,
        body: { email: email.trim().toLowerCase() },
      });
      setOtpRequested(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Could not send sign-in code.');
    } finally {
      setLoading(false);
    }
  }

  async function handleVerifyOtp(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setDisabledBanner(false);
    setLoading(true);
    try {
      const tokens = await apiRequest<SessionTokenResponse>('/auth/otp/verify', {
        method: 'POST',
        auth: false,
        body: {
          email: email.trim().toLowerCase(),
          otp: otp.trim(),
        },
      });
      const me = await completeSessionLogin(tokens);
      routeAfterLogin(me.role);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Invalid or expired sign-in code.');
    } finally {
      setLoading(false);
    }
  }

  if (disabledBanner) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50 px-4">
        <div className="snip-card w-full max-w-md p-8 text-center">
          <div className="mx-auto inline-flex h-12 w-12 items-center justify-center rounded-full bg-rose-50 text-rose-600">
            <ShieldAlert className="h-6 w-6" />
          </div>
          <h1 className="mt-4 text-xl font-bold text-slate-900">
            Your account is disabled
          </h1>
          <p className="mt-2 text-sm text-slate-600">
            An administrator has disabled access for{' '}
            <span className="font-medium text-slate-900">{email}</span>. Your existing short links still stay live and keep redirecting.
          </p>
          <p className="mt-2 text-xs text-slate-500">
            Contact your company administrator if you believe this is a mistake.
          </p>
          <button
            type="button"
            onClick={() => {
              setDisabledBanner(false);
              setPassword('');
              setOtp('');
            }}
            className="snip-btn-secondary mt-6 w-full"
          >
            Back
          </button>
        </div>
      </div>
    );
  }

  return (
    <div
      className={`flex min-h-screen flex-col items-center justify-center px-4 py-10 ${
        isAdminPortal ? 'bg-slate-950' : 'bg-slate-50'
      }`}
    >
      <div className="mb-6">
        <SnipLogo dark={isAdminPortal} badge={isAdminPortal ? 'ADMIN' : undefined} />
      </div>

      <div className="snip-card w-full max-w-md p-6 sm:p-8">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h1 className="text-xl font-bold tracking-tight text-slate-900">
              {isAdminPortal ? 'Admin sign in' : 'Sign in to Snip'}
            </h1>
            <p className="mt-1 text-sm text-slate-500">
              {isAdminPortal
                ? 'Manage users, roles, invitations and audit logs.'
                : 'Shorten links and view workspace analytics.'}
            </p>
          </div>
        </div>

        {/* Auto-detected workspace banner matching PDF p2 & p11 */}
        {domain && domain.includes('.') && (
          <div className="mt-4 flex items-center gap-2 rounded-lg border border-indigo-100 bg-indigo-50/70 px-3 py-2 text-xs text-indigo-800">
            <Building2 className="h-4 w-4 shrink-0 text-indigo-600" />
            <span>
              Company domain detected:{' '}
              <strong className="font-semibold">
                {formatCompanyNameFromDomain(domain)}
              </strong>{' '}
              (@{domain})
            </span>
          </div>
        )}

        {/* Mode selector */}
        <div className="mt-5 grid grid-cols-2 rounded-lg bg-slate-100 p-1 text-xs font-medium">
          <button
            type="button"
            onClick={() => {
              setMode('password');
              setError(null);
            }}
            className={`flex items-center justify-center gap-1.5 rounded-md py-2 transition ${
              mode === 'password'
                ? 'bg-white text-slate-900 shadow-sm'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            <Lock className="h-3.5 w-3.5" />
            Password
          </button>
          <button
            type="button"
            onClick={() => {
              setMode('otp');
              setError(null);
            }}
            className={`flex items-center justify-center gap-1.5 rounded-md py-2 transition ${
              mode === 'otp'
                ? 'bg-white text-slate-900 shadow-sm'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            <Mail className="h-3.5 w-3.5" />
            Email code
          </button>
        </div>

        {error && (
          <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-800">
            {error}
          </div>
        )}

        {mode === 'password' ? (
          <form onSubmit={handlePasswordLogin} className="mt-5 space-y-4">
            <div>
              <label className="mb-1.5 block text-sm font-medium text-slate-700">
                {isAdminPortal ? 'Admin email' : 'Work email'}
              </label>
              <input
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@acme.in"
                className="snip-input"
              />
            </div>

            <div>
              <div className="mb-1.5 flex items-center justify-between">
                <label className="text-sm font-medium text-slate-700">Password</label>
                <Link
                  to="/forgot-password"
                  className="text-xs font-medium text-indigo-600 hover:text-indigo-700"
                >
                  Forgot password?
                </Link>
              </div>
              <input
                type="password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Enter your password"
                className="snip-input"
              />
            </div>

            <button
              type="submit"
              disabled={loading}
              className="snip-btn-primary w-full"
            >
              {loading
                ? 'Signing in...'
                : isAdminPortal
                ? 'Sign in to admin console'
                : 'Sign in with password'}
              <ArrowRight className="h-4 w-4" />
            </button>
          </form>
        ) : !otpRequested ? (
          <form onSubmit={handleRequestOtp} className="mt-5 space-y-4">
            <div>
              <label className="mb-1.5 block text-sm font-medium text-slate-700">
                Work email
              </label>
              <input
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@acme.in"
                className="snip-input"
              />
            </div>

            <button
              type="submit"
              disabled={loading}
              className="snip-btn-primary w-full"
            >
              {loading ? 'Sending code...' : 'Email me a sign-in code'}
              <ArrowRight className="h-4 w-4" />
            </button>
          </form>
        ) : (
          <form onSubmit={handleVerifyOtp} className="mt-5 space-y-4">
            <div className="rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs text-slate-600">
              If <strong className="text-slate-900">{email}</strong> is active, a 6-digit sign-in code was sent. Valid for 10 minutes.
            </div>
            <div>
              <label className="mb-1.5 block text-sm font-medium text-slate-700">
                6-digit sign-in code
              </label>
              <input
                type="text"
                inputMode="numeric"
                maxLength={6}
                required
                value={otp}
                onChange={(e) => setOtp(e.target.value.replace(/\D/g, ''))}
                placeholder="000000"
                className="snip-input text-center font-mono text-lg tracking-[0.35em]"
                autoFocus
              />
            </div>
            <button
              type="submit"
              disabled={loading || otp.length !== 6}
              className="snip-btn-primary w-full"
            >
              {loading ? 'Verifying...' : 'Verify & sign in'}
            </button>
            <button
              type="button"
              onClick={() => {
                setOtpRequested(false);
                setOtp('');
                setError(null);
              }}
              className="snip-btn-secondary w-full text-xs"
            >
              Use a different email or resend
            </button>
          </form>
        )}

        {!isAdminPortal && (
          <div className="mt-5">
            <div className="relative flex items-center py-2">
              <div className="flex-grow border-t border-slate-200" />
              <span className="mx-3 text-xs text-slate-400">or</span>
              <div className="flex-grow border-t border-slate-200" />
            </div>
            <a
              href={`${API_BASE}/auth/google/login`}
              className="snip-btn-secondary mt-2 w-full"
            >
              <KeyRound className="h-4 w-4 text-slate-500" />
              Continue with Google
            </a>
          </div>
        )}

        {isAdminPortal && (
          <div className="mt-5 flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs text-amber-900">
            <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
            <span>
              Admin sessions end after 30 minutes without activity. Every action is written to the audit log.
            </span>
          </div>
        )}

        <div className="mt-6 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-4 text-xs text-slate-500">
          {isAdminPortal ? (
            <>
              <Link to="/signup" className="font-medium text-indigo-600 hover:text-indigo-700">
                Create a new workspace
              </Link>
              <Link to="/login" className="hover:text-slate-800">
                Member sign in →
              </Link>
            </>
          ) : (
            <>
              <span>New here? Ask your admin for an invite.</span>
              <Link to="/admin/login" className="font-medium text-indigo-600 hover:text-indigo-700">
                Admin sign in →
              </Link>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
