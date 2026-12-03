import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import {
  clearTokens,
  getRefreshToken,
  loadTokens,
  loginRequest,
  logoutRequest,
  refreshSession,
  saveTokens,
  setSessionExpiredHandler,
} from '../api/client';
import { readApiError } from '../api/errors';

/**
 * Auth state. There is no /me endpoint: the backend embeds `role` and
 * `full_name` as claims in the access token (backend/accounts/serializers.py),
 * so we decode them client-side — same as frontend/src/stores/auth.js.
 * Owner-only app: any other role is refused at login.
 */

export type User = { id: number; role: string; fullName: string; exp: number };

function decodeUser(accessToken: string): User {
  const payload = accessToken.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
  const padded = payload + '='.repeat((4 - (payload.length % 4)) % 4);
  const claims = JSON.parse(decodeURIComponent(escape(atob(padded))));
  return { id: claims.user_id, role: claims.role, fullName: claims.full_name, exp: claims.exp };
}

type AuthValue = {
  user: User | null;
  booting: boolean;
  login: (username: string, password: string) => Promise<{ ok: true } | { ok: false; error: string }>;
  logout: () => Promise<void>;
};

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [booting, setBooting] = useState(true);

  const endSession = useCallback(async () => {
    await clearTokens();
    setUser(null);
  }, []);

  // Restore on launch. The access token lasts 30 min but the refresh token 7
  // days, so an expired access token should refresh silently, not bounce to Login.
  useEffect(() => {
    setSessionExpiredHandler(() => setUser(null));
    (async () => {
      try {
        const { access, refresh } = await loadTokens();
        if (!access && !refresh) return;
        let token = access;
        let decoded: User | null = null;
        try {
          decoded = access ? decodeUser(access) : null;
        } catch {
          decoded = null;
        }
        if (!decoded || decoded.exp * 1000 < Date.now()) {
          token = await refreshSession();
          decoded = token ? decodeUser(token) : null;
        }
        if (decoded && decoded.role === 'OWNER') setUser(decoded);
        else if (decoded) await endSession();
        else await clearTokens();
      } finally {
        setBooting(false);
      }
    })();
    return () => setSessionExpiredHandler(null);
  }, [endSession]);

  const login = useCallback<AuthValue['login']>(
    async (username, password) => {
      try {
        const { access, refresh } = await loginRequest(username.trim(), password);
        const decoded = decodeUser(access);
        if (decoded.role !== 'OWNER') {
          return { ok: false, error: 'This app is for the club Owner. Use the web app for other roles.' };
        }
        await saveTokens(access, refresh);
        setUser(decoded);
        return { ok: true };
      } catch (err) {
        return { ok: false, error: readApiError(err, 'Login failed. Check your username and password.').message };
      }
    },
    [],
  );

  const logout = useCallback(async () => {
    const refresh = await getRefreshToken();
    if (refresh) await logoutRequest(refresh);
    await endSession();
  }, [endSession]);

  const value = useMemo(() => ({ user, booting, login, logout }), [user, booting, login, logout]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}
