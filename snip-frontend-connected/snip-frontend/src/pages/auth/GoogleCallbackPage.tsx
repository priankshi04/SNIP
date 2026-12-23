
import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Loader2, ShieldAlert } from 'lucide-react';

import { apiRequest } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import type { SessionTokenResponse } from '../../types/api';

function routeAfterLogin(role: string): string {
  if (role === 'ADMIN') return '/admin/users';
  if (role === 'MEMBER') return '/home';
  return '/workspaces';
}

export function GoogleCallbackPage() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { completeSessionLogin } = useAuth();

  const started = useRef(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (started.current) return;
    started.current = true;

    const code = searchParams.get('code');

    if (!code) {
      setError('Google login code is missing. Please try again.');
      return;
    }

    const finishGoogleLogin = async () => {
      try {
        const tokens = await apiRequest<SessionTokenResponse>(
          '/auth/google/exchange',
          {
            method: 'POST',
            auth: false,
            skipRefresh: true,
            body: { code },
          }
        );

        const user = await completeSessionLogin(tokens);

        navigate(routeAfterLogin(user.role), { replace: true });
      } catch (err) {
        setError(
          err instanceof Error
            ? err.message
            : 'Google login failed. Please try again.'
        );
      }
    };

    void finishGoogleLogin();
  }, [searchParams, completeSessionLogin, navigate]);

  if (error) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50 px-4">
        <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-8 text-center shadow-sm">
          <ShieldAlert className="mx-auto h-10 w-10 text-red-500" />

          <h1 className="mt-4 text-xl font-semibold text-slate-900">
            Google login failed
          </h1>

          <p className="mt-2 text-sm text-slate-600">{error}</p>

          <Link
            to="/login"
            className="snip-btn-primary mt-6 inline-flex w-full justify-center"
          >
            Return to login
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50">
      <div className="text-center">
        <Loader2 className="mx-auto h-9 w-9 animate-spin text-indigo-600" />
        <p className="mt-4 text-sm font-medium text-slate-700">
          Completing Google sign-in...
        </p>
      </div>
    </div>
  );
}
