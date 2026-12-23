import { useEffect, useState } from 'react';
import { apiRequest } from '../api/client';

/** Unread notification count for the sidebar. Loads on mount and whenever the page changes (no live push). */
export function useUnreadCount(trigger: string): number {
  const [unread, setUnread] = useState(0);
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await apiRequest<{ unread: number }>('/notifications/unread-count');
        if (!cancelled) setUnread(res.unread);
      } catch {
        // a failing badge must never break the page
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [trigger]);
  return unread;
}
