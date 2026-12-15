import { Building2, Clock, KeyRound, ShieldCheck } from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import { formatCompanyNameFromDomain } from '../../utils/format';
import { extractDomain } from '../../utils/password';

export function AdminWorkspaceDomainPage() {
  const { user } = useAuth();
  const domain = user ? extractDomain(user.email) : '';
  const company = domain ? formatCompanyNameFromDomain(domain) : 'Company';

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">
          Workspace & domain
        </h1>
        <p className="mt-1 text-sm text-slate-500">
          Company identity, allowed invitation domain, and security policy enforced by the backend.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
        <div className="snip-card space-y-4 p-6">
          <div className="flex items-center gap-2.5 text-sm font-semibold text-slate-900">
            <Building2 className="h-4 w-4 text-indigo-600" />
            Company domain
          </div>
          <dl className="space-y-3 text-sm">
            <div className="flex items-center justify-between border-b border-slate-100 pb-2.5">
              <dt className="text-slate-500">Organization</dt>
              <dd className="font-medium text-slate-900">{company}</dd>
            </div>
            <div className="flex items-center justify-between border-b border-slate-100 pb-2.5">
              <dt className="text-slate-500">Allowed email domain</dt>
              <dd className="rounded-md bg-indigo-50 px-2.5 py-0.5 font-mono text-xs font-semibold text-indigo-700">
                @{domain}
              </dd>
            </div>
            <div className="flex items-center justify-between">
              <dt className="text-slate-500">Tenant ID</dt>
              <dd className="font-mono text-xs text-slate-600">{user?.tenant_id}</dd>
            </div>
          </dl>
        </div>

        <div className="snip-card space-y-4 p-6">
          <div className="flex items-center gap-2.5 text-sm font-semibold text-slate-900">
            <KeyRound className="h-4 w-4 text-indigo-600" />
            Password policy
          </div>
          <ul className="space-y-2 text-sm text-slate-600">
            <li>• Minimum 12 characters (up to 72 UTF-8 bytes)</li>
            <li>• Must include uppercase, lowercase, number, and symbol</li>
            <li>• Hashed with bcrypt (12 salt rounds)</li>
            <li>• Personal email providers blocked on admin signup</li>
          </ul>
        </div>

        <div className="snip-card space-y-4 p-6">
          <div className="flex items-center gap-2.5 text-sm font-semibold text-slate-900">
            <Clock className="h-4 w-4 text-indigo-600" />
            Session & token lifetimes
          </div>
          <ul className="space-y-2 text-sm text-slate-600">
            <li>• Admin inactivity timeout: 30 minutes</li>
            <li>• Coordinator / Member / Viewer inactivity: 7 days</li>
            <li>• Refresh tokens: 30 days with reuse detection</li>
            <li>• Verification & login OTP codes: 10 minutes</li>
          </ul>
        </div>

        <div className="snip-card space-y-4 p-6">
          <div className="flex items-center gap-2.5 text-sm font-semibold text-slate-900">
            <ShieldCheck className="h-4 w-4 text-indigo-600" />
            Role separation
          </div>
          <p className="text-sm leading-relaxed text-slate-600">
            Admins manage users, invitations, roles, and audit logs. Coordinators create workspaces and manage team access and links inside them.
          </p>
        </div>
      </div>
    </div>
  );
}
