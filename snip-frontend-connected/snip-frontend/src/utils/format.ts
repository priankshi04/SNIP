export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  return d.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  });
}

export function formatShortDate(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  return d.toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  });
}

export function formatRelativeTime(iso: string | null | undefined): string {
  if (!iso) return 'Never';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return 'Never';
  const diffMs = Date.now() - d.getTime();
  const diffMin = Math.floor(diffMs / 60000);
  if (diffMin < 1) return 'Just now';
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHours = Math.floor(diffMin / 60);
  if (diffHours < 24) return `${diffHours}h ago`;
  const diffDays = Math.floor(diffHours / 24);
  if (diffDays < 30) return `${diffDays}d ago`;
  return formatShortDate(iso);
}

export function buildShortUrl(shortCode: string): string {
  const base =
    (import.meta.env.VITE_SHORT_BASE_URL as string | undefined) ||
    `${window.location.origin}/api`;
  return `${base.replace(/\/+$/, '')}/${shortCode}`;
}

export function displayShortPath(shortCode: string): string {
  return buildShortUrl(shortCode).replace(/^https?:\/\//, '');
}

export function addHoursIso(hours: number): string {
  return new Date(Date.now() + hours * 3600 * 1000).toISOString();
}

export function addDaysIso(days: number): string {
  return new Date(Date.now() + days * 24 * 3600 * 1000).toISOString();
}

export function formatCompanyNameFromDomain(domain: string): string {
  const root = domain.split('.')[0] || '';
  if (!root) return 'Workspace';
  return root.charAt(0).toUpperCase() + root.slice(1);
}

/** One readable line for a link's Activity list. */
export function describeActivity(action: string, details: Record<string, unknown> | null): string {
  const d = details ?? {};
  const s = (v: unknown) => (v === null || v === undefined || v === '' ? 'none' : String(v));
  switch (action) {
    case 'created':
      return 'created the link';
    case 'destination_changed':
      return `changed the destination\n${s(d.from)}  →  ${s(d.to)}`;
    case 'title_changed':
      return `changed the title\n${s(d.from)}  →  ${s(d.to)}`;
    case 'tags_added':
      return `added ${Array.isArray(d.tags) && d.tags.length > 1 ? 'tags' : 'tag'}\n${(d.tags as string[] | undefined)?.join(', ') ?? ''}`;
    case 'tags_removed':
      return `removed ${Array.isArray(d.tags) && d.tags.length > 1 ? 'tags' : 'tag'}\n${(d.tags as string[] | undefined)?.join(', ') ?? ''}`;
    case 'owner_changed':
      return `changed the owner\n${s(d.from)}  →  ${s(d.to)}`;
    case 'deleted':
      return 'moved the link to Trash';
    case 'restored':
      return 'restored the link from Trash';
    case 'shared':
      return `shared the link with ${s(d.with)}`;
    case 'share_removed':
      return `removed ${s(d.with)}'s access`;
    default:
      return action.replace(/_/g, ' ');
  }
}
