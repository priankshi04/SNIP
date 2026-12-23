import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import {
  apiRequest,
  clearStoredTokens,
  endSession,
  getStoredTokens,
  hasSession,
  markSignedIn,
  setOnUnauthorized,
  storeSetupToken,
} from '../api/client';
import type {
  CachedInviteMeta,
  CurrentUser,
  KnownUserEntry,
  SessionTokenResponse,
} from '../types/api';

interface AuthContextValue {
  user: CurrentUser | null;
  loading: boolean;
  setupToken: string | null;
  refreshUser: () => Promise<CurrentUser | null>;
  completeSessionLogin: (tokens: SessionTokenResponse) => Promise<CurrentUser>;
  beginPasswordSetup: (setupToken: string) => void;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

const INVITE_CACHE_KEY = 'snip_invite_meta_v1';
const DIRECTORY_CACHE_KEY = 'snip_user_directory_v1';

export function getInviteMetaMap(): Record<string, CachedInviteMeta> {
  try {
    const raw = localStorage.getItem(INVITE_CACHE_KEY);
    return raw ? (JSON.parse(raw) as Record<string, CachedInviteMeta>) : {};
  } catch {
    return {};
  }
}

export function saveInviteMeta(meta: CachedInviteMeta) {
  const map = getInviteMetaMap();
  map[meta.userId] = meta;
  localStorage.setItem(INVITE_CACHE_KEY, JSON.stringify(map));
}

export function getKnownUsersDirectory(tenantId?: string): KnownUserEntry[] {
  try {
    const key = tenantId ? `${DIRECTORY_CACHE_KEY}_${tenantId}` : DIRECTORY_CACHE_KEY;
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as KnownUserEntry[]) : [];
  } catch {
    return [];
  }
}

export function upsertKnownUsers(tenantId: string, entries: KnownUserEntry[]) {
  const key = `${DIRECTORY_CACHE_KEY}_${tenantId}`;
  const existing = getKnownUsersDirectory(tenantId);
  const byId = new Map(existing.map((e) => [e.id, e]));
  for (const entry of entries) {
    byId.set(entry.id, { ...byId.get(entry.id), ...entry });
  }
  localStorage.setItem(key, JSON.stringify(Array.from(byId.values())));
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [loading, setLoading] = useState(true);
  const [setupToken, setSetupToken] = useState<string | null>(
    () => getStoredTokens().setupToken
  );

  const logout = useCallback(() => {
    void endSession();            // the server ends the session and deletes the cookies; needs the CSRF cookie, so first
    clearStoredTokens();
    setSetupToken(null);
    setUser(null);
  }, []);

  const refreshUser = useCallback(async (): Promise<CurrentUser | null> => {
    if (!hasSession()) {
      setUser(null);
      return null;
    }
    try {
      const me = await apiRequest<CurrentUser>('/auth/me');
      setUser(me);
      upsertKnownUsers(me.tenant_id, [
        {
          id: me.user_id,
          full_name: me.full_name,
          email: me.email,
          role: me.role,
        },
      ]);
      return me;
    } catch {
      clearStoredTokens();
      setUser(null);
      return null;
    }
  }, []);

  useEffect(() => {
    setOnUnauthorized(() => {
      setUser(null);
    });
    (async () => {
      await refreshUser();
      setLoading(false);
    })();
  }, [refreshUser]);

  const completeSessionLogin = useCallback(
    // The API has already set the session cookies on the response that produced `_tokens` (whose values are empty here).
    async (_tokens?: SessionTokenResponse): Promise<CurrentUser> => {
      markSignedIn();
      setSetupToken(null);
      const me = await apiRequest<CurrentUser>('/auth/me');
      setUser(me);
      upsertKnownUsers(me.tenant_id, [
        {
          id: me.user_id,
          full_name: me.full_name,
          email: me.email,
          role: me.role,
        },
      ]);
      return me;
    },
    []
  );

  const beginPasswordSetup = useCallback((token: string) => {
    storeSetupToken(token);
    setSetupToken(token);
  }, []);

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        setupToken,
        refreshUser,
        completeSessionLogin,
        beginPasswordSetup,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used inside AuthProvider');
  }
  return ctx;
}
