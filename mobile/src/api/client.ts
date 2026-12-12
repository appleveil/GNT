import * as SecureStore from 'expo-secure-store';
import { API_BASE_URL } from '../config';
import { ApiError } from './errors';

/**
 * API client — port of frontend/src/api/axios.js.
 *  - Bearer access token on every request.
 *  - On a 401 (non-auth endpoint): one single-flight refresh via
 *    /api/auth/refresh/, then retry the original request once.
 *  - The backend ROTATES refresh tokens and blacklists the old one
 *    (SIMPLE_JWT ROTATE_REFRESH_TOKENS + BLACKLIST_AFTER_ROTATION), so the new
 *    refresh token MUST be persisted on every refresh.
 *  - A dead refresh token clears the session and notifies the auth layer.
 * Tokens live in SecureStore (Keychain / Keystore), never plain storage.
 */

const ACCESS_KEY = 'access_token';
const REFRESH_KEY = 'refresh_token';
const REQUEST_TIMEOUT_MS = 15000;

let accessToken: string | null = null;
let refreshPromise: Promise<string | null> | null = null;
let onSessionExpired: (() => void) | null = null;

export function setSessionExpiredHandler(fn: (() => void) | null) {
  onSessionExpired = fn;
}

export async function loadTokens(): Promise<{ access: string | null; refresh: string | null }> {
  const [access, refresh] = await Promise.all([
    SecureStore.getItemAsync(ACCESS_KEY),
    SecureStore.getItemAsync(REFRESH_KEY),
  ]);
  accessToken = access;
  return { access, refresh };
}

export async function saveTokens(access: string, refresh?: string | null) {
  accessToken = access;
  await SecureStore.setItemAsync(ACCESS_KEY, access);
  if (refresh) await SecureStore.setItemAsync(REFRESH_KEY, refresh); // rotated — see note above
}

export async function clearTokens() {
  accessToken = null;
  await Promise.all([SecureStore.deleteItemAsync(ACCESS_KEY), SecureStore.deleteItemAsync(REFRESH_KEY)]);
}

export async function getRefreshToken() {
  return SecureStore.getItemAsync(REFRESH_KEY);
}

async function parse(response: Response): Promise<unknown> {
  const text = await response.text();
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

async function rawFetch(path: string, init: RequestInit, token: string | null): Promise<Response> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json', Accept: 'application/json' };
  if (token) headers.Authorization = `Bearer ${token}`;
  // React Native's fetch has no timeout of its own: an unreachable host would leave the app
  // (including the boot spinner) waiting forever.
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  try {
    return await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      signal: controller.signal,
      headers: { ...headers, ...(init.headers as object) },
    });
  } catch {
    throw new ApiError('Cannot reach the server. Check your connection.', null, null);
  } finally {
    clearTimeout(timer);
  }
}

/** Refresh the access token (single flight). Returns the new token, or null if the session is dead. */
export function refreshSession(): Promise<string | null> {
  if (!refreshPromise) {
    refreshPromise = (async () => {
      const refresh = await getRefreshToken();
      if (!refresh) return null;
      try {
        const response = await rawFetch('/api/auth/refresh/', { method: 'POST', body: JSON.stringify({ refresh }) }, null);
        if (!response.ok) return null;
        const data = (await parse(response)) as { access: string; refresh?: string };
        await saveTokens(data.access, data.refresh);
        return data.access;
      } catch {
        return null; // network failure ≠ dead session; caller surfaces the original error
      }
    })().finally(() => {
      refreshPromise = null;
    });
  }
  return refreshPromise;
}

// In-flight request count, so the UI can show a visible "working…" indicator
// (added 2026-12-12). Subscribers are told whenever it changes.
let pendingRequests = 0;
const activityListeners = new Set<(pending: number) => void>();
export function subscribeActivity(fn: (pending: number) => void) {
  activityListeners.add(fn);
  fn(pendingRequests);
  return () => {
    activityListeners.delete(fn);
  };
}
function bumpPending(delta: number) {
  pendingRequests = Math.max(0, pendingRequests + delta);
  activityListeners.forEach((fn) => fn(pendingRequests));
}

async function request<T>(method: string, path: string, body?: unknown, params?: Record<string, unknown>): Promise<T> {
  bumpPending(1);
  try {
    return await requestInner<T>(method, path, body, params);
  } finally {
    bumpPending(-1);
  }
}

async function requestInner<T>(method: string, path: string, body?: unknown, params?: Record<string, unknown>): Promise<T> {
  let url = path;
  if (params) {
    const qs = Object.entries(params)
      .filter(([, v]) => v !== undefined && v !== null && v !== '')
      .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`)
      .join('&');
    if (qs) url += (url.includes('?') ? '&' : '?') + qs;
  }
  const init: RequestInit = { method, body: body === undefined ? undefined : JSON.stringify(body) };

  let response = await rawFetch(url, init, accessToken);
  if (response.status === 401 && !path.startsWith('/api/auth/')) {
    const fresh = await refreshSession();
    if (fresh) {
      response = await rawFetch(url, init, fresh);
    } else if (!(await getRefreshToken())) {
      await clearTokens();
      onSessionExpired?.();
    }
  }

  const data = await parse(response);
  if (!response.ok) {
    if (response.status === 401 && !path.startsWith('/api/auth/')) {
      await clearTokens();
      onSessionExpired?.();
    }
    const detail = data && typeof data === 'object' && 'detail' in data ? String((data as { detail: unknown }).detail) : null;
    throw new ApiError(detail ?? `Request failed (${response.status})`, response.status, data);
  }
  return data as T;
}

export const api = {
  get: <T,>(path: string, params?: Record<string, unknown>) => request<T>('GET', `/api${path}`, undefined, params),
  post: <T,>(path: string, body?: unknown) => request<T>('POST', `/api${path}`, body ?? {}),
  patch: <T,>(path: string, body?: unknown) => request<T>('PATCH', `/api${path}`, body ?? {}),
  put: <T,>(path: string, body?: unknown) => request<T>('PUT', `/api${path}`, body ?? {}),
  delete: <T,>(path: string) => request<T>('DELETE', `/api${path}`),
};

/** Auth endpoints bypass the refresh-retry (a 401 there means bad credentials). */
export async function loginRequest(username: string, password: string) {
  const response = await rawFetch('/api/auth/login/', { method: 'POST', body: JSON.stringify({ username, password }) }, null);
  const data = await parse(response);
  if (!response.ok) {
    throw new ApiError(
      response.status === 401 ? 'Login failed. Check your username and password.' : `Login failed (${response.status})`,
      response.status,
      data,
    );
  }
  return data as { access: string; refresh: string };
}

export async function logoutRequest(refresh: string) {
  try {
    await rawFetch('/api/auth/logout/', { method: 'POST', body: JSON.stringify({ refresh }) }, accessToken);
  } catch {
    /* ignore — local state is cleared regardless */
  }
}
