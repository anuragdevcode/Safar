import { configuredBase } from './apiClient';

export interface AuthUser {
  id: string;
  email: string;
  name: string;
  role: string;
}

export interface AuthStatus {
  authenticated: boolean;
  authRequired: boolean;
  signupEnabled: boolean;
  ownerName: string;
  contactHint: string;
  user: AuthUser | null;
}

export async function fetchAuthStatus(): Promise<AuthStatus> {
  const res = await fetch(`${configuredBase}/api/auth/me`, {
    method: 'GET',
    credentials: 'include',
    headers: { Accept: 'application/json' },
  });
  if (!res.ok) {
    throw new Error('Could not verify session status.');
  }
  return (await res.json()) as AuthStatus;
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
