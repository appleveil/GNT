/**
 * Backend address for this build. Injected at build time from
 * EXPO_PUBLIC_API_URL (eas.json build profiles; `.env.local` for plain
 * `expo start`). Must be the club's own address — the backend resolves the
 * club (tenant) from the Host header, so it has to match a tenants.Domain row.
 */
export const API_BASE_URL = (process.env.EXPO_PUBLIC_API_URL ?? '').replace(/\/+$/, '');

/** Shown on the login screen. Set per build profile (eas.json); the default is the original app's name. */
export const APP_NAME = process.env.EXPO_PUBLIC_APP_NAME || 'LPC Owner';
