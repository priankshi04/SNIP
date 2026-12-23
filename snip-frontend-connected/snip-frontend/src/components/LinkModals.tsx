import { useEffect, useRef, useState } from 'react';
import { Copy, Download, Loader2, Search, Share2, X } from 'lucide-react';
import { apiRequest, ApiError, downloadAuthed, fetchQrBlobUrl } from '../api/client';
import { Modal } from '../components/Modal';
import { useToast } from '../components/Toast';
import type { LinkShare, LinkShareDetail, ShareCandidate, SnipLink } from '../types/api';
import { addDaysIso, buildShortUrl, displayShortPath, formatShortDate } from '../utils/format';

export function parseTags(text: string): string[] {
  return Array.from(
    new Set(
      text
        .split(',')
        .map((t) => t.trim().toLowerCase())
        .filter(Boolean)
    )
  );
}

export function QrCodeModal({
  link,
  onClose,
}: {
  link: SnipLink | null;
  onClose: () => void;
}) {
  const [url, setUrl] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!link) return;
    let objectUrl: string | null = null;
    let cancelled = false;
    setLoading(true);
    setError(null);
    setUrl(null);

    fetchQrBlobUrl(link.id)
      .then((resUrl) => {
        if (cancelled) {
          URL.revokeObjectURL(resUrl);
          return;
        }
        objectUrl = resUrl;
        setUrl(resUrl);
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof ApiError ? err.detail : 'Unable to generate QR code.');
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [link]);

  return (
    <Modal
      open={Boolean(link)}
      onClose={onClose}
      title="QR code"
      subtitle={link ? displayShortPath(link.short_code) : undefined}
      maxWidth="max-w-sm"
    >
      <div className="flex flex-col items-center space-y-4">
        {loading ? (
          <div className="flex h-52 w-52 items-center justify-center rounded-xl border border-slate-200 bg-slate-50">
            <Loader2 className="h-6 w-6 animate-spin text-indigo-600" />
          </div>
        ) : error ? (
          <div className="w-full rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
            {error}
          </div>
        ) : url ? (
          <>
            <div className="rounded-2xl border border-slate-200 bg-white p-3 shadow-sm">
              <img
                src={url}
                alt={`QR code for ${link?.short_code}`}
                className="h-52 w-52 object-contain"
              />
            </div>
            <div className="grid w-full grid-cols-2 gap-2">
              <a
                href={url}
                download={`snip-${link?.short_code || 'link'}-qr.png`}
                className="snip-btn-primary"
              >
                <Download className="h-4 w-4" />
                PNG
              </a>
              <button
                type="button"
                className="snip-btn-secondary"
                onClick={() =>
                  link &&
                  downloadAuthed(
                    `/links/${link.id}/qr.svg?download=true`,
                    `snip-${link.short_code}-qr.svg`
                  ).catch(() => undefined)
                }
              >
                <Download className="h-4 w-4" />
                SVG
              </button>
            </div>
            <button
              type="button"
              className="snip-btn-secondary w-full"
              onClick={() => link && navigator.clipboard?.writeText(buildShortUrl(link.short_code))}
            >
              <Copy className="h-4 w-4" />
              Copy link
            </button>
            <p className="text-center text-xs text-slate-500">
              The code holds the short link, so you can change the destination after printing.
            </p>
          </>
        ) : null}
      </div>
    </Modal>
  );
}

export function EditLinkModal({
  link,
  onClose,
  onUpdated,
}: {
  link: SnipLink | null;
  onClose: () => void;
  onUpdated: (updated: SnipLink) => void;
}) {
  const { showToast } = useToast();
  const [destinationUrl, setDestinationUrl] = useState('');
  const [title, setTitle] = useState('');
  const [tagsText, setTagsText] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (link) {
      setDestinationUrl(link.destination_url);
      setTitle(link.title ?? '');
      setTagsText((link.tags ?? []).join(', '));
      setError(null);
    }
  }, [link]);

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    if (!link) return;
    setError(null);
    setSaving(true);
    try {
      const updated = await apiRequest<SnipLink>(`/links/${link.id}`, {
        method: 'PATCH',
        body: {
          destination_url: destinationUrl.trim(),
          title: title.trim() || null,
          tags: parseTags(tagsText),
        },
      });
      showToast('Link updated.', 'success');
      onUpdated(updated);
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Unable to update link.');
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal
      open={Boolean(link)}
      onClose={onClose}
      title="Edit link"
      subtitle={link ? displayShortPath(link.short_code) : undefined}
    >
      <form onSubmit={handleSave} className="space-y-4">
        {error && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-800">
            {error}
          </div>
        )}
        <div>
          <label className="mb-1.5 block text-sm font-medium text-slate-700">
            Destination URL
          </label>
          <input
            type="url"
            required
            value={destinationUrl}
            onChange={(e) => setDestinationUrl(e.target.value)}
            placeholder="https://example.com/campaign"
            className="snip-input"
          />
          <p className="mt-1 text-xs text-slate-500">
            Only valid http:// or https:// URLs are permitted. The short code stays unchanged.
          </p>
        </div>
        <div>
          <label className="mb-1.5 block text-sm font-medium text-slate-700">Title (optional)</label>
          <input
            type="text"
            maxLength={200}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Diwali playlist"
            className="snip-input"
          />
        </div>
        <div>
          <label className="mb-1.5 block text-sm font-medium text-slate-700">Tags (optional)</label>
          <input
            type="text"
            value={tagsText}
            onChange={(e) => setTagsText(e.target.value)}
            placeholder="poster, festive"
            className="snip-input"
          />
          <p className="mt-1 text-xs text-slate-500">Separate tags with commas. Up to 10.</p>
        </div>
        <div className="flex justify-end gap-2 pt-2">
          <button type="button" onClick={onClose} className="snip-btn-secondary">
            Cancel
          </button>
          <button type="submit" disabled={saving} className="snip-btn-primary">
            {saving ? 'Saving...' : 'Save changes'}
          </button>
        </div>
      </form>
    </Modal>
  );
}

export function ShareLinkModal({
  link,
  onClose,
  onShared,
}: {
  link: SnipLink | null;
  onClose: () => void;
  onShared?: (share: LinkShare) => void;
}) {
  const { showToast } = useToast();

  const [query, setQuery] = useState('');
  const [candidates, setCandidates] = useState<ShareCandidate[]>([]);
  const [searching, setSearching] = useState(false);
  const [selected, setSelected] = useState<ShareCandidate | null>(null);
  const [expiryPreset, setExpiryPreset] = useState<'7d' | '30d' | 'custom'>('30d');
  const [customDate, setCustomDate] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const seq = useRef(0);
  const [already, setAlready] = useState<LinkShareDetail[]>([]);

  async function loadAlready(linkId: string) {
    try {
      setAlready(await apiRequest<LinkShareDetail[]>(`/links/${linkId}/shares`));
    } catch {
      setAlready([]);
    }
  }

  async function removeShare(userId: string) {
    if (!link) return;
    try {
      await apiRequest(`/links/${link.id}/shares/${userId}`, { method: 'DELETE' });
      setAlready((prev) => prev.filter((s) => s.user_id !== userId));
      showToast('Access removed.', 'success');
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Unable to remove access.');
    }
  }

  useEffect(() => {
    if (link) {
      loadAlready(link.id);
      setError(null);
      setQuery('');
      setCandidates([]);
      setSelected(null);
      setExpiryPreset('30d');
      setCustomDate('');
    }
  }, [link]);

  // Search Viewers by name / email as the person types (empty search lists a few).
  useEffect(() => {
    if (!link || selected) return;
    const mine = ++seq.current;
    setSearching(true);
    const timer = window.setTimeout(async () => {
      try {
        const rows = await apiRequest<ShareCandidate[]>(
          `/links/${link.id}/share-candidates?search=${encodeURIComponent(query.trim())}&limit=12`
        );
        if (mine === seq.current) setCandidates(rows);
      } catch (err) {
        if (mine === seq.current) {
          setCandidates([]);
          setError(err instanceof ApiError ? err.detail : 'Unable to search people.');
        }
      } finally {
        if (mine === seq.current) setSearching(false);
      }
    }, 250);
    return () => window.clearTimeout(timer);
  }, [query, link, selected]);

  async function handleShare(e: React.FormEvent) {
    e.preventDefault();
    if (!link || !selected) return;
    setError(null);

    // Every share has an end date (PRD FRS3): 7 days, 30 days (default) or a date.
    let expiresAt: string | undefined;
    if (expiryPreset === '7d') {
      expiresAt = addDaysIso(7);
    } else if (expiryPreset === '30d') {
      expiresAt = addDaysIso(30);
    } else if (customDate) {
      expiresAt = new Date(customDate).toISOString();
    }

    setSaving(true);
    try {
      const share = await apiRequest<LinkShare>(`/links/${link.id}/shares`, {
        method: 'POST',
        body: {
          user_id: selected.user_id,
          expires_at: expiresAt,
        },
      });
      showToast(`Shared with ${selected.full_name}.`, 'success');
      onShared?.(share);
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Unable to share link.');
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal
      open={Boolean(link)}
      onClose={onClose}
      title={link ? `Share stats for ${displayShortPath(link.short_code)}` : 'Share link'}
      subtitle="The person can see this one link and its stats - nothing else in the workspace - and can't change it."
    >
      <form onSubmit={handleShare} className="space-y-4">
        {error && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-800">
            {error}
          </div>
        )}

        <div>
          <label
            htmlFor="share-search"
            className="mb-1.5 block text-sm font-medium text-slate-700"
          >
            Share with
          </label>

          {selected ? (
            <div className="flex items-center justify-between gap-2 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-2">
              <div className="min-w-0">
                <div className="truncate text-sm font-medium text-slate-900">
                  {selected.full_name}
                </div>
                <div className="truncate text-xs text-slate-500">
                  {selected.email} · Viewer
                </div>
              </div>
              <button
                type="button"
                onClick={() => setSelected(null)}
                aria-label="Choose someone else"
                className="rounded-md p-1 text-slate-500 hover:bg-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          ) : (
            <>
              <div className="relative">
                <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                <input
                  id="share-search"
                  type="text"
                  autoComplete="off"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Search by name or email"
                  className="snip-input pl-9 text-sm"
                />
              </div>

              <ul className="mt-2 max-h-56 divide-y divide-slate-100 overflow-auto rounded-lg border border-slate-200">
                {searching && candidates.length === 0 && (
                  <li className="px-3 py-2.5 text-xs text-slate-400">Searching...</li>
                )}
                {!searching && candidates.length === 0 && (
                  <li className="px-3 py-2.5 text-xs text-slate-500">
                    No Viewers found. Not listed? Ask an admin to invite them as a Viewer.
                  </li>
                )}
                {candidates.map((c) => (
                  <li key={c.user_id}>
                    <button
                      type="button"
                      disabled={!c.eligible}
                      onClick={() => setSelected(c)}
                      className={`flex w-full items-center justify-between gap-3 px-3 py-2 text-left ${
                        c.eligible
                          ? 'hover:bg-slate-50'
                          : 'cursor-not-allowed bg-slate-50/60 opacity-60'
                      }`}
                    >
                      <span className="min-w-0">
                        <span className="block truncate text-sm font-medium text-slate-900">
                          {c.full_name}
                        </span>
                        <span className="block truncate text-xs text-slate-500">
                          {c.email}
                        </span>
                      </span>
                      <span className="shrink-0 text-[11px] font-medium text-slate-500">
                        {c.eligible ? 'Viewer' : c.reason}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </>
          )}
          <p className="mt-1.5 text-xs text-slate-500">
            Only active Viewers can be picked: invited by an admin and signed in at least
            once. To give a Member access, add them to the workspace instead.
          </p>
        </div>

        <div>
          <label className="mb-2 block text-sm font-medium text-slate-700">
            Access ends
          </label>
          <div className="grid grid-cols-3 gap-2">
            {(
              [
                { id: '7d', label: 'In 7 days' },
                { id: '30d', label: 'In 30 days' },
                { id: 'custom', label: 'Pick a date' },
              ] as const
            ).map((opt) => (
              <button
                key={opt.id}
                type="button"
                onClick={() => setExpiryPreset(opt.id)}
                className={`rounded-lg border px-3 py-2 text-xs font-medium ${
                  expiryPreset === opt.id
                    ? 'border-indigo-600 bg-indigo-50 text-indigo-700'
                    : 'border-slate-200 text-slate-700 hover:bg-slate-50'
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>

          {expiryPreset === 'custom' && (
            <input
              type="datetime-local"
              required
              value={customDate}
              onChange={(e) => setCustomDate(e.target.value)}
              className="snip-input mt-2.5 text-xs"
            />
          )}
        </div>

        <div>
          <div className="mb-2 text-sm font-medium text-slate-700">Already shared with</div>
          {already.length === 0 ? (
            <p className="text-xs text-slate-500">Not shared with anyone individually yet.</p>
          ) : (
            <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200">
              {already.map((s) => (
                <li key={s.share_id} className="flex items-center justify-between gap-3 px-3 py-2 text-xs">
                  <span className="min-w-0">
                    <span className="block truncate font-medium text-slate-900">{s.full_name}</span>
                    <span className="block truncate text-slate-500">
                      until {formatShortDate(s.expires_at)} · shared by {s.shared_by_name}
                    </span>
                  </span>
                  <button
                    type="button"
                    onClick={() => removeShare(s.user_id)}
                    className="shrink-0 rounded-md border border-rose-200 px-2.5 py-1 font-medium text-rose-700 hover:bg-rose-50"
                  >
                    Remove
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="flex justify-end gap-2 pt-2">
          <button type="button" onClick={onClose} className="snip-btn-secondary">
            Cancel
          </button>
          <button
            type="submit"
            disabled={saving || !selected}
            className="snip-btn-primary disabled:opacity-50"
          >
            <Share2 className="h-4 w-4" />
            {saving ? 'Sharing...' : 'Share'}
          </button>
        </div>
      </form>
    </Modal>
  );
}
