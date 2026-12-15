import { Check, X } from 'lucide-react';
import type { PasswordCheckResult } from '../utils/password';

export function PasswordChecklist({
  password,
  check,
  disallowHint,
}: {
  password: string;
  check: PasswordCheckResult;
  disallowHint?: string;
}) {
  const barColors = [
    'bg-slate-200',
    'bg-rose-500',
    'bg-amber-500',
    'bg-indigo-500',
    'bg-emerald-500',
  ];

  const rules = [
    { ok: check.minLength, label: 'At least 12 characters' },
    { ok: check.hasUpperAndLower, label: 'Upper & lower case letters' },
    { ok: check.hasDigit, label: 'At least one number' },
    { ok: check.hasSymbol, label: 'At least one symbol' },
    {
      ok: password.length > 0 && check.noPersonalInfo,
      label: disallowHint || "Doesn't contain your name or company",
    },
  ];

  return (
    <div className="space-y-3">
      <div className="space-y-1.5">
        <div className="flex items-center justify-between text-xs">
          <span className="text-slate-500">Password strength</span>
          <span
            className={`font-medium ${
              check.score >= 4
                ? 'text-emerald-600'
                : check.score === 3
                ? 'text-indigo-600'
                : check.score === 2
                ? 'text-amber-600'
                : 'text-slate-500'
            }`}
          >
            {password ? check.label : 'Enter a password'}
          </span>
        </div>
        <div className="grid grid-cols-4 gap-1.5">
          {[1, 2, 3, 4].map((step) => (
            <div
              key={step}
              className={`h-1.5 rounded-full transition-colors ${
                password && check.score >= step
                  ? barColors[check.score]
                  : 'bg-slate-200'
              }`}
            />
          ))}
        </div>
      </div>

      <ul className="grid grid-cols-1 gap-1.5 text-xs sm:grid-cols-2">
        {rules.map((rule) => (
          <li
            key={rule.label}
            className={`flex items-center gap-1.5 ${
              password && rule.ok ? 'text-emerald-700' : 'text-slate-500'
            }`}
          >
            {password && rule.ok ? (
              <Check className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
            ) : (
              <X className="h-3.5 w-3.5 shrink-0 text-slate-300" />
            )}
            <span>{rule.label}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
