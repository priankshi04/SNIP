import { useEffect, useState } from 'react';
import { Download, Loader2, Share2 } from 'lucide-react';
import { apiRequest, ApiError, fetchQrBlobUrl } from '../api/client';
import { Modal } from '../components/Modal';
import { useToast } from '../components/Toast';
import { getKnownUsersDirectory, useAuth } from '../context/AuthContext';
import type { LinkShare, SnipLink } from '../types/api';
import { addDaysIso, displayShortPath } from '../utils/format';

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
            <a
              href={url}
              download={`snip-${link?.short_code || 'link'}-qr.png`}
              className="snip-btn-primary w-full"
            >
              <Download className="h-4 w-4" />
              Download PNG
            </a>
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
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (link) {
      setDestinationUrl(link.destination_url);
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
        body: { destination_url: destinationUrl.trim() },
      });
      showToast('Destination URL updated.', 'success');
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
      title="Edit destination URL"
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
        <div className="flex justify-end gap-2 pt-2">
          <button type="button" onClick={onClose} className="snip-btn-secondary">
            Cancel
          </button>
          <button type="submit" disabled={saving} className="snip-btn-primary">
            {saving ? 'Saving...' : 'Save destination'}
          </button>
        </div>
      </form>
    </Modal>
  );
}

const SHARE_CACHE_KEY = 'snip_link_shares_v1';

export function getCachedSharesForLink(linkId: string): LinkShare[] {
  try {
    const raw = localStorage.getItem(SHARE_CACHE_KEY);
    const map = raw ? (JSON.parse(raw) as Record<string, LinkShare[]>) : {};
    return map[linkId] || [];
  } catch {
    return [];
  }
}

export function saveCachedShare(share: LinkShare) {
  try {
    const raw = localStorage.getItem(SHARE_CACHE_KEY);
    const map = raw ? (JSON.parse(raw) as Record<string, LinkShare[]>) : {};
    const existing = (map[share.link_id] || []).filter(
      (s) => s.user_id !== share.user_id
    );
    map[share.link_id] = [share, ...existing];
    localStorage.setItem(SHARE_CACHE_KEY, JSON.stringify(map));
  } catch {
    // ignore storage errors
  }
}

export function removeCachedShare(linkId: string, userId: string) {
  try {
    const raw = localStorage.getItem(SHARE_CACHE_KEY);
    const map = raw ? (JSON.parse(raw) as Record<string, LinkShare[]>) : {};
    map[linkId] = (map[linkId] || []).filter((s) => s.user_id !== userId);
    localStorage.setItem(SHARE_CACHE_KEY, JSON.stringify(map));
  } catch {
    // ignore
  }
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
  const { user } = useAuth();
  const { showToast } = useToast();

  const [recipientUserId, setRecipientUserId] = useState('');
  const [expiryPreset, setExpiryPreset] = useState<'7d' | '30d' | 'custom'>('30d');
  const [customDate, setCustomDate] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const knownViewers = (user ? getKnownUsersDirectory(user.tenant_id) : []).filter(
    (entry) => !entry.role || entry.role === 'VIEWER'
  );

  useEffect(() => {
    if (link) {
      setError(null);
      setRecipientUserId('');
      setExpiryPreset('30d');
      setCustomDate('');
    }
  }, [link]);

  async function handleShare(e: React.FormEvent) {
    e.preventDefault();
    if (!link) return;
    setError(null);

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
          user_id: recipientUserId.trim(),
          expires_at: expiresAt,
        },
      });
      saveCachedShare(share);
      showToast('Link shared with Viewer.', 'success');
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
      title="Share link with a Viewer"
      subtitle={
        link
          ? `Grant an active company Viewer read access to ${displayShortPath(
              link.short_code
            )}.`
          : undefined
      }
    >
      <form onSubmit={handleShare} className="space-y-4">
        {error && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-800">
            {error}
          </div>
        )}

        <div>
          <label className="mb-1.5 block text-sm font-medium text-slate-700">
            Viewer User ID (UUID)
          </label>
          <input
            type="text"
            required
            value={recipientUserId}
            onChange={(e) => setRecipientUserId(e.target.value)}
            placeholder="Paste active Viewer's user UUID"
            className="snip-input font-mono text-xs"
          />
          {knownViewers.length > 0 && (
            <div className="mt-2 space-y-1">
              <div className="text-[11px] font-medium text-slate-500">
                Quick-pick known Viewers:
              </div>
              <div className="flex flex-wrap gap-1.5">
                {knownViewers.map((v) => (
                  <button
                    key={v.id}
                    type="button"
                    onClick={() => setRecipientUserId(v.id)}
                    className={`rounded-md border px-2 py-1 text-xs transition ${
                      recipientUserId === v.id
                        ? 'border-indigo-600 bg-indigo-50 text-indigo-700'
                        : 'border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100'
                    }`}
                  >
                    {v.full_name} ({v.email})
                  </button>
                ))}
              </div>
            </div>
          )}
          <p className="mt-1.5 text-xs text-slate-500">
            Only active, email-verified Viewers can receive individual link shares.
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
                { id: 'custom', label: 'Custom date' },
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

        <div className="flex justify-end gap-2 pt-2">
          <button type="button" onClick={onClose} className="snip-btn-secondary">
            Cancel
          </button>
          <button type="submit" disabled={saving} className="snip-btn-primary">
            <Share2 className="h-4 w-4" />
            {saving ? 'Sharing...' : 'Share'}
          </button>
        </div>
      </form>
    </Modal>
  );
}
