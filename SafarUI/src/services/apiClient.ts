import type { TripState, UserProfile, UserIntent, WorkspaceStateSnapshot } from '../schemas/events';
import { dispatchAgentEvent } from './eventDispatcher';

export interface ApiClientConfig {
  baseUrl: string;
  timeoutMs?: number;
  retries?: number;
}

export interface ApiResponse<T = unknown> {
  ok: boolean;
  status: number;
  data?: T;
  error?: string;
}

/**
 * Dedicated REST API Client for future Safar backend integration.
 * Keeps secrets strictly on the backend — browser sends only session-scoped
 * UserIntents and sanitized WorkspaceStateSnapshots.
 */
export class SafarApiClient {
  private readonly baseUrl: string;
  private readonly timeoutMs: number;
  private readonly retries: number;
  private readonly snapshotInFlight = new Set<string>();
  private readonly pendingSnapshots = new Map<
    string,
    {
      snapshot: WorkspaceStateSnapshot;
      waiters: Array<(res: ApiResponse<{ accepted: boolean }>) => void>;
    }
  >();

  constructor(config: ApiClientConfig) {
    this.baseUrl = config.baseUrl.replace(/\/$/, '');
    this.timeoutMs = config.timeoutMs ?? 50000;
    this.retries = config.retries ?? 1;
  }

  private async request<T>(
    path: string,
    init: RequestInit,
    attempt = 0
  ): Promise<ApiResponse<T>> {
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), this.timeoutMs);
    const parentSignal = init.signal;
    const onParentAbort = () => controller.abort();
    let requestSignal: AbortSignal = controller.signal;
    if (parentSignal) {
      if (typeof AbortSignal.any === 'function') {
        requestSignal = AbortSignal.any([controller.signal, parentSignal]);
      } else if (parentSignal.aborted) {
        controller.abort();
      } else {
        parentSignal.addEventListener('abort', onParentAbort, { once: true });
      }
    }
    const method = (init.method ?? 'GET').toUpperCase();
    const canRetry = method === 'GET' || method === 'HEAD' || method === 'PUT' || method === 'DELETE';

    try {
      const res = await fetch(`${this.baseUrl}${path}`, {
        credentials: 'include',
        ...init,
        signal: requestSignal,
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
          ...(init.headers ?? {}),
        },
      });

      if (!res.ok) {
        if (res.status === 401 && !path.startsWith('/api/auth/')) {
          window.dispatchEvent(new CustomEvent('safar:unauthorized'));
        }
        const text = await res.text().catch(() => '');
        if (canRetry && attempt < this.retries && res.status >= 500) {
          return this.request<T>(path, init, attempt + 1);
        }
        return {
          ok: false,
          status: res.status,
          error: text || `Backend returned HTTP ${res.status}`,
        };
      }

      if (res.status === 204 || res.status === 205 || res.headers.get('content-length') === '0') {
        return { ok: true, status: res.status, data: undefined as T };
      }
      const raw = await res.text();
      if (!raw.trim()) {
        return { ok: true, status: res.status, data: undefined as T };
      }
      const data = JSON.parse(raw) as T;
      return { ok: true, status: res.status, data };
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') {
        return { ok: false, status: 499, error: 'Request cancelled or timed out.' };
      }
      if (canRetry && attempt < this.retries) {
        return this.request<T>(path, init, attempt + 1);
      }
      return {
        ok: false,
        status: 0,
        error: err instanceof Error ? err.message : 'Network error reaching backend.',
      };
    } finally {
      window.clearTimeout(timer);
      parentSignal?.removeEventListener('abort', onParentAbort);
    }
  }

  async createSession(snapshot: WorkspaceStateSnapshot): Promise<ApiResponse<{ sessionId: string; sarvam: boolean }>> {
    return this.request('/api/sessions', {
      method: 'POST',
      body: JSON.stringify({ snapshot }),
    });
  }

  async sendIntent(
    intent: UserIntent,
    snapshot: WorkspaceStateSnapshot,
    signal?: AbortSignal
  ): Promise<ApiResponse<{ events?: unknown[]; reply?: string; model?: string; latency_ms?: number }>> {
    const res = await this.request<{
      events?: unknown[];
      reply?: string;
      model?: string;
      latency_ms?: number;
    }>('/api/intents', {
      method: 'POST',
      signal,
      body: JSON.stringify({ intent, snapshot }),
    });

    if (res.ok && Array.isArray(res.data?.events)) {
      for (const evt of res.data.events) {
        await dispatchAgentEvent(evt);
      }
    }

    return res;
  }

  syncSnapshot(snapshot: WorkspaceStateSnapshot): Promise<ApiResponse<{ accepted: boolean }>> {
    const sid = snapshot.sessionId;
    return new Promise((resolve) => {
      const queued = this.pendingSnapshots.get(sid);
      if (this.snapshotInFlight.has(sid)) {
        if (!queued) {
          this.pendingSnapshots.set(sid, { snapshot, waiters: [resolve] });
          return;
        }
        // Only overwrite the queued snapshot if it is at least as new.
        if (snapshot.stateRevision >= queued.snapshot.stateRevision) {
          queued.snapshot = snapshot;
        }
        queued.waiters.push(resolve);
        return;
      }

      void this.flushSnapshot(sid, snapshot, [resolve]);
    });
  }

  private async flushSnapshot(
    sid: string,
    initial: WorkspaceStateSnapshot,
    initialWaiters: Array<(res: ApiResponse<{ accepted: boolean }>) => void>
  ): Promise<void> {
    this.snapshotInFlight.add(sid);
    let current = initial;
    let waiters = initialWaiters;

    try {
      while (true) {
        const res = await this.request<{ accepted: boolean }>(
          `/api/sessions/${encodeURIComponent(sid)}/snapshot`,
          {
            method: 'PUT',
            body: JSON.stringify(current),
          }
        );
        for (const resolve of waiters) resolve(res);

        const next = this.pendingSnapshots.get(sid);
        if (!next) break;
        this.pendingSnapshots.delete(sid);
        current = next.snapshot;
        waiters = next.waiters;
      }
    } finally {
      this.snapshotInFlight.delete(sid);
      const stray = this.pendingSnapshots.get(sid);
      if (stray) {
        this.pendingSnapshots.delete(sid);
        void this.flushSnapshot(sid, stray.snapshot, stray.waiters);
      }
    }
  }

  async cancelTurn(sessionId: string, turnId: string): Promise<ApiResponse<{ cancelled: boolean }>> {
    return this.request(`/api/sessions/${encodeURIComponent(sessionId)}/turns/${encodeURIComponent(turnId)}/cancel`, {
      method: 'POST',
    });
  }

  workspace() {
    return this.request<{ trips: TripState[]; profile: UserProfile | null }>('/api/workspace', { method: 'GET' });
  }

  saveProfile(profile: UserProfile) {
    return this.request('/api/profile', { method: 'PUT', body: JSON.stringify(profile) });
  }

  saveTrip(trip: TripState) {
    return this.request('/api/trips/' + encodeURIComponent(trip.id), {
      method: 'PUT', body: JSON.stringify({ ...trip, pendingInspiration: null }),
    });
  }

  deleteTrip(id: string) {
    return this.request('/api/trips/' + encodeURIComponent(id), { method: 'DELETE' });
  }

  async fetchHealth(): Promise<ApiResponse<{ status: string; model?: string }>> {
    return this.request('/health', { method: 'GET' });
  }
}

export const configuredBase =
  (import.meta as ImportMeta & { env?: Record<string, string | undefined> }).env
    ?.VITE_SAFAR_API_URL ?? '';

export const safarApiClient = new SafarApiClient({ baseUrl: configuredBase });
