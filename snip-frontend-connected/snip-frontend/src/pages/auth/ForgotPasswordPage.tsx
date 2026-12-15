import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowLeft, ArrowRight, Check, KeyRound, Mail } from 'lucide-react';
import { apiRequest, ApiError } from '../../api/client';
import { PasswordChecklist } from '../../components/PasswordChecklist';
import { SnipLogo } from '../../components/SnipLogo';
import { evaluatePassword } from '../../utils/password';

type Method = 'otp' | 'link';
type Step = 1 | 2 | 3;

export function ForgotPasswordPage() {
  const [method, setMethod] = useState<Method>('otp');
  const [step, setStep] = useState<Step>(1);

  const [email, setEmail] = useState('');
  const [otp, setOtp] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [linkSentMessage, setLinkSentMessage] = useState<string | null>(null);

  const passwordCheck = useMemo(() => evaluatePassword(newPassword), [newPassword]);

  async function handleRequestReset(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const endpoint =
        method === 'otp'
          ? '/auth/password/forgot/otp'
          : '/auth/password/forgot/link';
      const res = await apiRequest<{ message: string }>(endpoint, {
        method: 'POST',
        auth: false,
        body: { email: email.trim().toLowerCase() },
      });

      if (method === 'otp') {
        setStep(2);
      } else {
        setLinkSentMessage(res.message);
        setStep(2);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Unable to send reset instructions.');
    } finally {
      setLoading(false);
    }
  }

  async function handleVerifyOtpReset(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (!/^\d{6}$/.test(otp.trim())) {
      setError('Enter the 6-digit code sent to your email.');
      return;
    }
    if (!passwordCheck.isValid) {
      setError('Password does not meet all security requirements.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setError('Passwords do not match.');
      return;
    }

    setLoading(true);
    try {
      await apiRequest<{ message: string }>('/auth/password/reset/otp/verify', {
        method: 'POST',
        auth: false,
        body: {
          email: email.trim().toLowerCase(),
          otp: otp.trim(),
          new_password: newPassword,
        },
      });
      setStep(3);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Invalid or expired reset code.');
    } finally {
      setLoading(false);
    }
  }

  const stepperLabels = [
    { id: 1, label: 'Email' },
    { id: 2, label: method === 'otp' ? 'Code & password' : 'Reset link' },
    { id: 3, label: 'Done' },
  ];

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-slate-50 px-4 py-10">
      <div className="mb-6">
        <SnipLogo />
      </div>

      <div className="snip-card w-full max-w-md p-6 sm:p-8">
        {/* Stepper matching PDF p12 */}
        <div className="mb-6 flex items-center justify-between text-xs">
          {stepperLabels.map((item, idx) => (
            <div key={item.id} className="flex items-center gap-1.5">
              <span
                className={`flex h-6 w-6 items-center justify-center rounded-full font-semibold ${
                  step > item.id
                    ? 'bg-emerald-500 text-white'
                    : step === item.id
                    ? 'bg-indigo-600 text-white'
                    : 'bg-slate-100 text-slate-500'
                }`}
              >
                {step > item.id ? <Check className="h-3.5 w-3.5" /> : item.id}
              </span>
              <span
                className={
                  step === item.id ? 'font-medium text-slate-900' : 'text-slate-500'
                }
              >
                {item.label}
              </span>
              {idx < stepperLabels.length - 1 && (
                <span className="mx-1 text-slate-300">→</span>
              )}
            </div>
          ))}
        </div>

        {step === 1 && (
          <>
            <h1 className="text-xl font-bold text-slate-900">Forgot your password?</h1>
            <p className="mt-1 text-sm text-slate-500">
              Choose how you’d like to reset your password. Active sessions will be signed out once updated.
            </p>

            <div className="mt-4 grid grid-cols-2 rounded-lg bg-slate-100 p-1 text-xs font-medium">
              <button
                type="button"
                onClick={() => setMethod('otp')}
                className={`rounded-md py-2 transition ${
                  method === 'otp'
                    ? 'bg-white text-slate-900 shadow-sm'
                    : 'text-slate-600'
                }`}
              >
                6-digit reset code
              </button>
              <button
                type="button"
                onClick={() => setMethod('link')}
                className={`rounded-md py-2 transition ${
                  method === 'link'
                    ? 'bg-white text-slate-900 shadow-sm'
                    : 'text-slate-600'
                }`}
              >
                Magic reset link
              </button>
            </div>

            {error && (
              <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-800">
                {error}
              </div>
            )}

            <form onSubmit={handleRequestReset} className="mt-5 space-y-4">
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
              <button type="submit" disabled={loading} className="snip-btn-primary w-full">
                {loading
                  ? 'Sending...'
                  : method === 'otp'
                  ? 'Send reset code'
                  : 'Send reset link'}
                <ArrowRight className="h-4 w-4" />
              </button>
            </form>
          </>
        )}

        {step === 2 && method === 'otp' && (
          <>
            <h1 className="text-xl font-bold text-slate-900">Enter code & new password</h1>
            <p className="mt-1 text-sm text-slate-500">
              If <span className="font-medium text-slate-900">{email}</span> is eligible, a 6-digit reset code has been sent (valid for 10 minutes).
            </p>

            {error && (
              <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-800">
                {error}
              </div>
            )}

            <form onSubmit={handleVerifyOtpReset} className="mt-5 space-y-4">
              <div>
                <label className="mb-1.5 block text-sm font-medium text-slate-700">
                  6-digit code
                </label>
                <input
                  type="text"
                  inputMode="numeric"
                  maxLength={6}
                  required
                  value={otp}
                  onChange={(e) => setOtp(e.target.value.replace(/\D/g, ''))}
                  placeholder="123456"
                  className="snip-input text-center font-mono text-lg tracking-[0.35em]"
                />
              </div>

              <div>
                <label className="mb-1.5 block text-sm font-medium text-slate-700">
                  New password
                </label>
                <input
                  type="password"
                  required
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder="At least 12 characters"
                  className="snip-input"
                />
                <div className="mt-3 rounded-lg border border-slate-100 bg-slate-50 p-3">
                  <PasswordChecklist password={newPassword} check={passwordCheck} />
                </div>
              </div>

              <div>
                <label className="mb-1.5 block text-sm font-medium text-slate-700">
                  Confirm new password
                </label>
                <input
                  type="password"
                  required
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder="Type it again"
                  className="snip-input"
                />
              </div>

              <button type="submit" disabled={loading} className="snip-btn-primary w-full">
                {loading ? 'Updating password...' : 'Reset password'}
              </button>
            </form>
          </>
        )}

        {step === 2 && method === 'link' && (
          <div className="text-center">
            <div className="mx-auto inline-flex h-12 w-12 items-center justify-center rounded-full bg-indigo-50 text-indigo-600">
              <Mail className="h-6 w-6" />
            </div>
            <h1 className="mt-4 text-xl font-bold text-slate-900">Check your inbox</h1>
            <p className="mt-2 text-sm text-slate-600">
              {linkSentMessage ||
                'If your account is eligible, password reset instructions have been sent.'}
            </p>
            <p className="mt-2 text-xs text-slate-500">
              Reset links expire after 15 minutes and can only be used once.
            </p>
            <button
              type="button"
              onClick={() => setStep(1)}
              className="snip-btn-secondary mt-6 w-full"
            >
              Try another email
            </button>
          </div>
        )}

        {step === 3 && (
          <div className="text-center">
            <div className="mx-auto inline-flex h-12 w-12 items-center justify-center rounded-full bg-emerald-50 text-emerald-600">
              <KeyRound className="h-6 w-6" />
            </div>
            <h1 className="mt-4 text-xl font-bold text-slate-900">Password updated</h1>
            <p className="mt-2 text-sm text-slate-600">
              Your password has been reset and existing sessions were signed out. You can sign in now with your new password.
            </p>
            <Link to="/login" className="snip-btn-primary mt-6 w-full">
              Go to sign in
              <ArrowRight className="h-4 w-4" />
            </Link>
          </div>
        )}

        <div className="mt-6 border-t border-slate-100 pt-4 text-center text-xs text-slate-500">
          <Link to="/login" className="inline-flex items-center gap-1 hover:text-slate-800">
            <ArrowLeft className="h-3.5 w-3.5" />
            Back to sign in
          </Link>
        </div>
      </div>
    </div>
  );
}
