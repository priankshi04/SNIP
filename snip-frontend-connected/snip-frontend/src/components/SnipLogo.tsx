export function SnipLogo({
  dark = false,
  badge,
}: {
  dark?: boolean;
  badge?: string;
}) {
  return (
    <div className="inline-flex items-center gap-2.5">
      <span className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 font-mono text-sm font-bold text-white shadow-sm">
        s/
      </span>
      <span
        className={`text-lg font-bold tracking-tight ${
          dark ? 'text-white' : 'text-slate-900'
        }`}
      >
        snip
      </span>
      {badge && (
        <span
          className={`rounded-md px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider ${
            dark
              ? 'bg-indigo-500/20 text-indigo-300 ring-1 ring-indigo-400/30'
              : 'bg-indigo-50 text-indigo-700 ring-1 ring-indigo-200'
          }`}
        >
          {badge}
        </span>
      )}
    </div>
  );
}
