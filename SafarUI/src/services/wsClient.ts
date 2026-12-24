import type { UserIntent, WorkspaceStateSnapshot } from '../schemas/events';
import { dispatchAgentEvent } from './eventDispatcher';
import { useSafarStore } from '../store/useSafarStore';

export interface WsClientOptions {
  url: string;
  sessionId: string;
  maxReconnectAttempts?: number;
}

/**
 * Dedicated WebSocket Client for real-time voice-first streaming agent events.
 * Features exponential-backoff reconnect, heartbeat pings, structured intent
 * emission, turn cancellation, and direct handoff to `dispatchAgentEvent()`.
 */
export class SafarWsClient {
  private socket: WebSocket | null = null;
  private readonly url: string;
  private readonly sessionId: string;
  private readonly maxReconnectAttempts: number;
  private reconnectAttempts = 0;
  private reconnectTimer: number | null = null;
  private heartbeatTimer: number | null = null;
  private manuallyClosed = false;

  constructor(options: WsClientOptions) {
    this.url = options.url;
    this.sessionId = options.sessionId;
    this.maxReconnectAttempts = options.maxReconnectAttempts ?? 5;
  }

  connect(): void {
    if (this.socket && (this.socket.readyState === WebSocket.OPEN || this.socket.readyState === WebSocket.CONNECTING)) {
      return;
    }

    this.manuallyClosed = false;
    const store = useSafarStore.getState();
    store.patchAgent({ connectionStatus: 'connecting' });

    try {
      const target = `${this.url}${this.url.includes('?') ? '&' : '?'}sessionId=${encodeURIComponent(this.sessionId)}`;
      this.socket = new WebSocket(target);
    } catch {
      store.patchAgent({ connectionStatus: 'error', error: 'Invalid WebSocket endpoint.' });
      return;
    }

    this.socket.onopen = () => {
      this.reconnectAttempts = 0;
      useSafarStore.getState().patchAgent({ connectionStatus: 'connected', error: null });
      this.startHeartbeat();
    };

    this.socket.onmessage = (msg) => {
      try {
        const parsed: unknown = JSON.parse(String(msg.data));
        if ((parsed as { type?: string })?.type !== 'server.pong') void dispatchAgentEvent(parsed);
      } catch {
        useSafarStore.getState().appendLog({
          direction: 'error',
          label: 'WS parse error',
          detail: 'Received non-JSON frame from backend.',
        });
      }
    };

    this.socket.onerror = () => {
      useSafarStore.getState().patchAgent({
        connectionStatus: 'error',
        error: 'WebSocket connection interrupted.',
      });
    };

    this.socket.onclose = () => {
      this.stopHeartbeat();
      if (this.manuallyClosed) {
        useSafarStore.getState().patchAgent({ connectionStatus: 'disconnected' });
        return;
      }
      const current = useSafarStore.getState();
      if (current.agent.isResearching || ['understanding', 'speaking'].includes(current.agent.status) || current.booking.status === 'loading') {
        current.cancelTurn(current.agent.activeTurnId ?? undefined, 'Connection interrupted');
        current.patchUi({ errorBanner: 'Connection interrupted. Please repeat the last request.' });
        if (current.booking.status === 'loading') current.patchBooking({ status: 'error', error: 'Request interrupted. Retry the preview.' });
      }
      this.scheduleReconnect();
    };
  }

  sendIntent(intent: UserIntent, snapshot: WorkspaceStateSnapshot): boolean {
    if (!this.socket || this.socket.readyState !== WebSocket.OPEN) {
      return false;
    }
    this.socket.send(
      JSON.stringify({
        type: 'client.intent',
        intent,
        snapshot,
      })
    );
    return true;
  }

  sendCancelTurn(turnId: string): boolean {
    if (!this.socket || this.socket.readyState !== WebSocket.OPEN) {
      return false;
    }
    this.socket.send(
      JSON.stringify({
        type: 'client.cancel_turn',
        sessionId: this.sessionId,
        turnId,
        timestamp: new Date().toISOString(),
      })
    );
    return true;
  }

  disconnect(): void {
    this.manuallyClosed = true;
    this.stopHeartbeat();
    if (this.reconnectTimer) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    this.socket?.close();
    this.socket = null;
  }

  private startHeartbeat(): void {
    this.stopHeartbeat();
    this.heartbeatTimer = window.setInterval(() => {
      if (this.socket?.readyState === WebSocket.OPEN) {
        this.socket.send(JSON.stringify({ type: 'client.ping', ts: Date.now() }));
      }
    }, 25000);
  }

  private stopHeartbeat(): void {
    if (this.heartbeatTimer) {
      window.clearInterval(this.heartbeatTimer);
      this.heartbeatTimer = null;
    }
  }

  private scheduleReconnect(): void {
    if (this.reconnectAttempts >= this.maxReconnectAttempts) {
      useSafarStore.getState().patchAgent({ connectionStatus: 'error' });
      return;
    }
    const delay = Math.min(12000, 800 * 2 ** this.reconnectAttempts);
    this.reconnectAttempts += 1;
    useSafarStore.getState().patchAgent({ connectionStatus: 'connecting' });
    this.reconnectTimer = window.setTimeout(() => this.connect(), delay);
  }
}

const configuredWs =
  (import.meta as ImportMeta & { env?: Record<string, string | undefined> }).env
    ?.VITE_SAFAR_WS_URL ?? window.location.origin.replace(/^http/, 'ws') + '/ws/safar';

export function createConfiguredWsClient(sessionId: string): SafarWsClient | null {
  return configuredWs ? new SafarWsClient({ url: configuredWs, sessionId }) : null;
}
