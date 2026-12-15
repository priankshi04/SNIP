import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, Check, Mail, ShieldCheck, Sparkles } from 'lucide-react';
import { apiRequest, ApiError } from '../../api/client';
import { PasswordChecklist } from '../../components/PasswordChecklist';
import { SnipLogo } from '../../components/SnipLogo';
import type { SignupResponse } from '../../types/api';
import { evaluatePassword, extractDomain, isPublicEmailDomain } from '../../utils/password';

type Step = 1 | 2 | 3;

export function AdminSignupPage() {
  const [step, setStep] = useState<Step>(1);

  const [fullName, setFullName] = useState('');
  const [workEmail, setWorkEmail] = useState('');
  const [companyName, setCompanyName] = useState('');
  const [workspaceName, setWorkspaceName] = useState('');
  const [domainOverride, setDomainOverride] = useState('');
  const [password, setPassword] = useState('');
  const [agreed, setAgreed] = useState(false);

  const [otp, setOtp] = useState('');
  const [signupMeta, setSignupMeta] = useState<SignupResponse | null>(null);
  const [resendsRemaining, setResendsRemaining] = useState<number | null>(5);

  const [submitting, setSubmitting] = useState(false);
  const [resending, setResending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);

  const derivedDomain = extractDomain(workEmail);
  const companyDomain = (domainOverride || derivedDomain).trim().toLowerCase();
  const isPersonalEmail = Boolean(derivedDomain && isPublicEmailDomain(derivedDomain));

  const passwordCheck = useMemo(
    () => evaluatePassword(password, [fullName, companyName, workspaceName]),
    [password, fullName, companyName, workspaceName]
  );

  async function handleCreateWorkspace(e: React.FormEvent) {
    e.preventDefault();
    setError(null);

    if (isPersonalEmail) {
      setError('Please use your company email address (personal domains like Gmail or Yahoo are not allowed).');
      return;
    }
    if (!companyDomain || !companyDomain.includes('.')) {
      setError('Enter a valid company email domain.');
      return;
    }
    if (derivedDomain !== companyDomain) {
      setError('Your work email domain must match your company email domain.');
      return;
    }
    if (!passwordCheck.isValid) {
      setError('Please satisfy all password requirements before continuing.');
      return;
    }
    if (!agreed) {
      setError('Please agree to the Terms of Service and Privacy Policy.');
      return;
    }

    setSubmitting(true);
    try {
      const res = await apiRequest<SignupResponse>('/auth/signup', {
        method: 'POST',
        auth: false,
        body: {
          full_name: fullName.trim(),
          work_email: workEmail.trim().toLowerCase(),
          company_name: companyName.trim(),
          workspace_name: workspaceName.trim() || companyName.trim(),
          company_email_domain: companyDomain,
          password,
        },
      });
      setSignupMeta(res);
      setStep(2);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Unable to create workspace.');
    } finally {
      setSubmitting(false);
    }
  }

  async function handleVerifyEmail(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setInfoMsg(null);
    const cleanOtp = otp.trim();
    if (!/^\d{6}$/.test(cleanOtp)) {
      setError('Enter the 6-digit verification code from your inbox.');
      return;
    }

    setSubmitting(true);
    try {
      await apiRequest<{ message: string }>('/auth/verify-email', {
        method: 'POST',
        auth: false,
        body: {
          email: signupMeta?.email || workEmail.trim().toLowerCase(),
          otp: cleanOtp,
        },
      });
      setStep(3);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Verification failed.');
    } finally {
      setSubmitting(false);
    }
  }

  async function handleResendOtp() {
    setError(null);
    setInfoMsg(null);
    setResending(true);
    try {
      const res = await apiRequest<{
        message: string;
        resends_remaining?: number;
      }>('/auth/resend-verification-otp', {
        method: 'POST',
        auth: false,
        body: { email: signupMeta?.email || workEmail.trim().toLowerCase() },
      });
      setInfoMsg(res.message);
      if (typeof res.resends_remaining === 'number') {
        setResendsRemaining(res.resends_remaining);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Could not resend code.');
    } finally {
      setResending(false);
    }
  }

  const sidebarSteps = [
    { num: 1, label: 'Your account', desc: 'Company, domain & workspace' },
    { num: 2, label: 'Verify email', desc: '6-digit code sent to work inbox' },
    { num: 3, label: 'Ready', desc: 'Sign in to your admin console' },
  ];

  return (
    <div className="flex min-h-screen flex-col lg:flex-row">
      {/* Left dark navy panel matching PDF p1 */}
      <aside className="flex w-full flex-col justify-between bg-slate-900 px-8 py-8 text-white lg:w-80 lg:shrink-0">
        <div>
          <SnipLogo dark badge="ADMIN" />
          <p className="mt-6 text-xs font-medium uppercase tracking-wider text-slate-400">
            Workspace Setup
          </p>

          <ol className="mt-5 space-y-5">
            {sidebarSteps.map((s) => {
              const isDone = step > s.num;
              const isActive = step === s.num;
              return (
                <li key={s.num} className="flex items-start gap-3">
                  <span
                    className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${
                      isDone
                        ? 'bg-emerald-500 text-white'
                        : isActive
                        ? 'bg-indigo-600 text-white ring-4 ring-indigo-500/20'
                        : 'bg-slate-800 text-slate-400'
                    }`}
                  >
                    {isDone ? <Check className="h-3.5 w-3.5" /> : s.num}
                  </span>
                  <div>
                    <div
                      className={`text-sm font-medium ${
                        isActive || isDone ? 'text-white' : 'text-slate-400'
                      }`}
                    >
                      {s.label}
                    </div>
                    <div className="text-xs text-slate-400">{s.desc}</div>
                  </div>
                </li>
              );
            })}
          </ol>
        </div>

        <div className="mt-10 border-t border-slate-800 pt-5 text-xs text-slate-400">
          Already have a workspace?{' '}
          <Link
            to="/admin/login"
            className="font-medium text-indigo-400 hover:text-indigo-300"
          >
            Admin sign in
          </Link>
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex flex-1 items-center justify-center px-4 py-10 sm:px-8">
        <div className="w-full max-w-lg">
          {step === 1 && (
            <div className="snip-card p-6 sm:p-8">
              <div className="text-xs font-semibold uppercase tracking-wider text-indigo-600">
                Step 1 of 3
              </div>
              <h1 className="mt-1 text-2xl font-bold tracking-tight text-slate-900">
                Create your workspace
              </h1>
              <p className="mt-1 text-sm text-slate-500">
                Set up your company account on Snip. You’ll start as the company Admin.
              </p>

              {error && (
                <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
                  {error}
                </div>
              )}

              <form onSubmit={handleCreateWorkspace} className="mt-6 space-y-4">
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
                    placeholder="Priya Menon"
                    className="snip-input"
                  />
                </div>

                <div>
                  <label className="mb-1.5 block text-sm font-medium text-slate-700">
                    Work email
                  </label>
                  <input
                    type="email"
                    required
                    value={workEmail}
                    onChange={(e) => setWorkEmail(e.target.value)}
                    placeholder="priya@acme.in"
                    className="snip-input"
                  />
                  {isPersonalEmail && (
                    <p className="mt-1 text-xs text-rose-600">
                      Personal email providers (Gmail, Yahoo, Outlook) cannot register a company workspace.
                    </p>
                  )}
                </div>

                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <div>
                    <label className="mb-1.5 block text-sm font-medium text-slate-700">
                      Company name
                    </label>
                    <input
                      type="text"
                      required
                      minLength={2}
                      value={companyName}
                      onChange={(e) => setCompanyName(e.target.value)}
                      placeholder="Acme Retail"
                      className="snip-input"
                    />
                  </div>

                  <div>
                    <label className="mb-1.5 block text-sm font-medium text-slate-700">
                      First workspace name
                    </label>
                    <input
                      type="text"
                      required
                      minLength={2}
                      value={workspaceName}
                      onChange={(e) => setWorkspaceName(e.target.value)}
                      placeholder="Marketing"
                      className="snip-input"
                    />
                  </div>
                </div>

                <div>
                  <label className="mb-1.5 block text-sm font-medium text-slate-700">
                    Company email domain
                  </label>
                  <div className="flex items-center rounded-lg border border-slate-300 bg-slate-50 px-3.5 py-2.5 text-sm">
                    <span className="text-slate-400">@</span>
                    <input
                      type="text"
                      value={domainOverride || derivedDomain}
                      onChange={(e) => setDomainOverride(e.target.value)}
                      placeholder="acme.in"
                      className="ml-1 w-full bg-transparent text-slate-900 focus:outline-none"
                    />
                  </div>
                  <p className="mt-1 text-xs text-slate-500">
                    Derived from your work email. Future team invites must use this domain.
                  </p>
                </div>

                <div>
                  <label className="mb-1.5 block text-sm font-medium text-slate-700">
                    Password
                  </label>
                  <input
                    type="password"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="At least 12 characters"
                    className="snip-input"
                  />
                  <div className="mt-3 rounded-lg border border-slate-100 bg-slate-50 p-3">
                    <PasswordChecklist password={password} check={passwordCheck} />
                  </div>
                </div>

                <label className="flex items-start gap-2.5 pt-1 text-xs text-slate-600">
                  <input
                    type="checkbox"
                    checked={agreed}
                    onChange={(e) => setAgreed(e.target.checked)}
                    className="mt-0.5 h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-600"
                  />
                  <span>
                    I agree to the Snip Terms of Service and confirm I am authorized to set up this company domain.
                  </span>
                </label>

                <button
                  type="submit"
                  disabled={submitting}
                  className="snip-btn-primary w-full"
                >
                  {submitting ? 'Creating workspace...' : 'Create workspace'}
                  <ArrowRight className="h-4 w-4" />
                </button>
              </form>
            </div>
          )}

          {step === 2 && (
            <div className="snip-card p-6 sm:p-8">
              <div className="inline-flex h-11 w-11 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600">
                <Mail className="h-5 w-5" />
              </div>
              <div className="mt-4 text-xs font-semibold uppercase tracking-wider text-indigo-600">
                Step 2 of 3
              </div>
              <h1 className="mt-1 text-2xl font-bold tracking-tight text-slate-900">
                Verify your work email
              </h1>
              <p className="mt-1 text-sm text-slate-500">
                We sent a 6-digit verification code to{' '}
                <span className="font-medium text-slate-900">
                  {signupMeta?.email || workEmail}
                </span>
                . It expires in {signupMeta?.otp_expires_in_minutes ?? 10} minutes.
              </p>

              {error && (
                <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
                  {error}
                </div>
              )}
              {infoMsg && (
                <div className="mt-4 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
                  {infoMsg}
                </div>
              )}

              <form onSubmit={handleVerifyEmail} className="mt-6 space-y-4">
                <div>
                  <label className="mb-1.5 block text-sm font-medium text-slate-700">
                    6-digit verification code
                  </label>
                  <input
                    type="text"
                    inputMode="numeric"
                    maxLength={6}
                    value={otp}
                    onChange={(e) => setOtp(e.target.value.replace(/\D/g, ''))}
                    placeholder="123456"
                    className="snip-input text-center font-mono text-lg tracking-[0.35em]"
                    autoFocus
                  />
                </div>

                <button
                  type="submit"
                  disabled={submitting}
                  className="snip-btn-primary w-full"
                >
                  {submitting ? 'Verifying...' : 'Verify email & activate account'}
                </button>
              </form>

              <div className="mt-5 flex items-center justify-between border-t border-slate-100 pt-4 text-xs text-slate-500">
                <span>
                  {resendsRemaining !== null
                    ? `${resendsRemaining} resend${resendsRemaining === 1 ? '' : 's'} remaining today`
                    : "Didn't receive the code?"}
                </span>
                <button
                  type="button"
                  onClick={handleResendOtp}
                  disabled={resending}
                  className="font-medium text-indigo-600 hover:text-indigo-700 disabled:opacity-50"
                >
                  {resending ? 'Sending...' : 'Resend code'}
                </button>
              </div>
            </div>
          )}

          {step === 3 && (
            <div className="snip-card p-6 sm:p-8">
              <div className="inline-flex h-12 w-12 items-center justify-center rounded-xl bg-emerald-50 text-emerald-600">
                <Sparkles className="h-6 w-6" />
              </div>
              <div className="mt-4 text-xs font-semibold uppercase tracking-wider text-emerald-600">
                Step 3 of 3 · Ready
              </div>
              <h1 className="mt-1 text-2xl font-bold tracking-tight text-slate-900">
                {companyName || 'Your company'} is ready on Snip
              </h1>
              <p className="mt-2 text-sm text-slate-600">
                Your Admin account for <span className="font-medium text-slate-900">@{companyDomain}</span> and initial workspace{' '}
                <span className="font-medium text-slate-900">{workspaceName || companyName}</span> are active.
              </p>

              <div className="mt-5 flex items-start gap-3 rounded-xl border border-indigo-100 bg-indigo-50/60 p-4 text-xs text-indigo-900">
                <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-indigo-600" />
                <div>
                  Admin sessions expire after 30 minutes of inactivity, and all team invitations and role changes are recorded in the Audit Log.
                </div>
              </div>

              <div className="mt-6 flex flex-col gap-3 sm:flex-row">
                <Link to="/admin/login" className="snip-btn-primary flex-1 text-center">
                  Sign in to admin console
                  <ArrowRight className="h-4 w-4" />
                </Link>
              </div>
            </div>
          )}
        </div>
      </main>
    </div>
  );
}
