import { configuredBase } from './apiClient';

export interface AuthUser {
  id: string;
  email: string;
  name: string;
  role: string;
  isGuest?: boolean;
}

export interface AuthStatus {
  authenticated: boolean;
  authRequired: boolean;
  signupEnabled: boolean;
  demoGuestEnabled?: boolean;
  ownerName: string;
  contactHint: string;
  user: AuthUser | null;
}

export async function fetchAuthStatus(timeoutMs = 45000): Promise<AuthStatus> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    let res = await fetch(`${configuredBase}/api/auth/me`, {
      method: 'GET',
      credentials: 'include',
      headers: { Accept: 'application/json' },
      signal: controller.signal,
    });
    if (res.status === 404) {
      res = await fetch(`${configuredBase}/api/auth/status`, {
        method: 'GET',
        credentials: 'include',
        headers: { Accept: 'application/json' },
        signal: controller.signal,
      });
    }
    if (!res.ok) {
      throw new Error('Could not verify session status.');
    }
    const data = (await res.json()) as AuthStatus;
    return {
      ...data,
      demoGuestEnabled: data.demoGuestEnabled ?? true,
    };
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw new Error('Safar took too long to wake up. Please retry.');
    }
    throw err;
  } finally {
    window.clearTimeout(timer);
  }
}

export async function loginAsGuest(): Promise<
  { ok: true; user: AuthUser } | { ok: false; error: string }
> {
  const res = await fetch(`${configuredBase}/api/auth/guest`, {
    method: 'POST',
    credentials: 'include',
    headers: { Accept: 'application/json' },
  });
  const data = (await res.json().catch(() => ({}))) as { user?: AuthUser; detail?: string };
  if (!res.ok || !data.user) {
    return {
      ok: false,
      error:
        data.detail ||
        (res.status === 403
          ? 'Guest demo mode is currently disabled on this server.'
          : res.status === 429
            ? 'Guest demo rate limit reached. Please wait a minute and retry.'
            : 'Could not start demo guest session.'),
    };
  }
  return { ok: true, user: { ...data.user, isGuest: true } };
}

export async function loginWithPassword(
  email: string,
  password: string,
): Promise<{ ok: true; user: AuthUser } | { ok: false; error: string }> {
  const res = await fetch(`${configuredBase}/api/auth/login`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify({ email: email.trim(), password }),
  });
  const data = (await res.json().catch(() => ({}))) as { user?: AuthUser; detail?: string };
  if (!res.ok || !data.user) {
    return {
      ok: false,
      error: data.detail || 'Invalid email or password.',
    };
  }
  return { ok: true, user: data.user };
}

export async function logoutSession(): Promise<void> {
  await fetch(`${configuredBase}/api/auth/logout`, {
    method: 'POST',
    credentials: 'include',
    headers: { Accept: 'application/json' },
  }).catch(() => {});
}
