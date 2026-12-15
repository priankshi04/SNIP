import type { UserRole, UserStatus, WorkspaceRole } from '../types/api';

const ROLE_STYLES: Record<string, string> = {
  ADMIN: 'bg-indigo-50 text-indigo-700 ring-indigo-200',
  COORDINATOR: 'bg-violet-50 text-violet-700 ring-violet-200',
  MEMBER: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
  VIEWER: 'bg-slate-100 text-slate-700 ring-slate-200',
};

export function RoleBadge({ role }: { role: UserRole | WorkspaceRole | string }) {
  const normalized = role.toUpperCase();
  const label = normalized.charAt(0) + normalized.slice(1).toLowerCase();
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset ${
        ROLE_STYLES[normalized] || 'bg-slate-100 text-slate-700 ring-slate-200'
      }`}
    >
      {label}
    </span>
  );
}

export function StatusBadge({
  status,
  revoked,
  expired,
}: {
  status: UserStatus | string;
  revoked?: boolean;
  expired?: boolean;
}) {
  if (status === 'ACTIVE') {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-700 ring-1 ring-inset ring-emerald-200">
        <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
        Active
      </span>
    );
  }
  if (status === 'PENDING') {
    if (revoked) {
      return (
        <span className="inline-flex items-center gap-1.5 rounded-full bg-rose-50 px-2.5 py-0.5 text-xs font-medium text-rose-700 ring-1 ring-inset ring-rose-200">
          <span className="h-1.5 w-1.5 rounded-full bg-rose-500" />
          Invite revoked
        </span>
      );
    }
    if (expired) {
      return (
        <span className="inline-flex items-center gap-1.5 rounded-full bg-amber-50 px-2.5 py-0.5 text-xs font-medium text-amber-700 ring-1 ring-inset ring-amber-200">
          <span className="h-1.5 w-1.5 rounded-full bg-amber-500" />
          Invite expired
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-medium text-indigo-700 ring-1 ring-inset ring-indigo-200">
        <span className="h-1.5 w-1.5 rounded-full bg-indigo-500" />
        Invite sent
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-600 ring-1 ring-inset ring-slate-200">
      <span className="h-1.5 w-1.5 rounded-full bg-slate-400" />
      Disabled
    </span>
  );
}
