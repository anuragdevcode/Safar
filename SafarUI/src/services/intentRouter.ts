import type { UserIntent } from '../schemas/events';
import { useSafarStore } from '../store/useSafarStore';
import { computeBudget } from './budget';
import { safarApiClient } from './apiClient';
import { createConfiguredWsClient, type SafarWsClient } from './wsClient';
import { clearMockTimers, processIntentWithMockBackend } from './mockBackend';
import { dispatchEventBatch } from './eventDispatcher';

let wsClient: SafarWsClient | null = null;

// [TEMP LOCAL LLM TEST — START]
// Optional bridge to local `llama.py` (qwen2.5:3b) for chat/voice replies.
// Set VITE_LOCAL_LLM_URL to override or set USE_LOCAL_LLM_TEST = false / delete this block to disable.
const LOCAL_LLM_BASE_URL =
  (import.meta as ImportMeta & { env?: Record<string, string | undefined> }).env
    ?.VITE_LOCAL_LLM_URL ?? 'http://127.0.0.1:8000';
const USE_LOCAL_LLM_TEST = true;

async function fetchLocalLlamaReply(params: {
  message: string;
  source: 'voice' | 'chat';
  history: { role: string; text: string }[];
  turnId: string;
  sessionId: string;
  stateRevision: number;
}): Promise<{ reply: string; events?: unknown[]; model: string; latencyMs?: number } | null> {
  const store = useSafarStore.getState();
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), 45000);
  try {
    const budgetEstimate = computeBudget(store.trip, store.research.destinationsById);
    const res = await fetch(`${LOCAL_LLM_BASE_URL}${params.source === 'voice' ? '/api/voice' : '/api/chat'}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      signal: controller.signal,
      body: JSON.stringify({
        message: params.message,
        source: params.source,
        sessionId: params.sessionId,
        turnId: params.turnId,
        stateRevision: params.stateRevision,
        history: params.history.slice(-8),
        trip: {
          origin: store.trip.origin,
          destinationId: store.trip.destinationId,
          travellers: store.trip.travellers,
          month: store.trip.month,
          days: store.trip.days,
          budgetPerPerson: store.trip.budgetPerPerson,
          estimatedTotalPerPerson: budgetEstimate.totalPerPerson,
          transportMode: store.trip.transportMode,
          stayStyle: store.trip.stayStyle,
          interests: store.trip.interests,
          dietary: store.trip.dietary,
          view: store.trip.view,
          phase: store.trip.phase,
          selectedExperienceIds: store.trip.selectedExperienceIds,
        },
      }),
    });
    if (!res.ok) return null;
    const data = (await res.json()) as {
      reply?: string;
      events?: unknown[];
      model?: string;
      latency_ms?: number;
    };
    if (!data.reply) return null;
    if (useSafarStore.getState().agent.cancelledTurnIds.includes(params.turnId)) {
      return null;
    }
    return {
      reply: data.reply,
      events: Array.isArray(data.events) ? data.events : undefined,
      model: data.model ?? 'local-model',
      latencyMs: data.latency_ms,
    };
  } catch {
    return null;
  } finally {
    window.clearTimeout(timer);
  }
}
// [TEMP LOCAL LLM TEST — END]

export function initRealtimeTransport(): void {
  const { sessionId } = useSafarStore.getState().agent;
  if (!wsClient) {
    wsClient = createConfiguredWsClient(sessionId);
    if (wsClient) {
      useSafarStore.getState().patchAgent({ provider: 'ws' });
      wsClient.connect();
    } else if (safarApiClient) {
      useSafarStore.getState().patchAgent({ provider: 'rest' });
    } else {
      useSafarStore.getState().patchAgent({ provider: 'mock', connectionStatus: 'connected' });
    }
  }
}

export function disposeRealtimeTransport(): void {
  clearMockTimers();
  wsClient?.disconnect();
  wsClient = null;
}

/**
 * Single bidirectional intent funnel:
 * Every manual click, form edit, map selection, confirmation, cancellation,
 * and voice transcript emits a structured `UserIntent` paired with a live
 * serialized `WorkspaceStateSnapshot`.
 */
export async function emitUserIntent(
  type: UserIntent['type'],
  payload: Record<string, unknown> = {},
  options?: { onLocalReply?: (text: string, awaitingConfirmation?: boolean) => void }
): Promise<UserIntent> {
  const store = useSafarStore.getState();
  const isTurnStarter = type === 'user.message' || type === 'user.voice';
  const priorHistory = isTurnStarter
    ? store.conversation.turns.map((t) => ({ role: t.role, text: t.text }))
    : [];

  // Cancel any in-flight research automatically when a new conversational turn begins
  if (isTurnStarter && store.agent.isResearching && store.agent.activeTurnId) {
    clearMockTimers();
    wsClient?.sendCancelTurn(store.agent.activeTurnId);
    store.cancelTurn(store.agent.activeTurnId, 'Paused for your update');
  }

  const turnId = isTurnStarter ? store.startTurn() : store.agent.activeTurnId ?? store.startTurn();
  const snapshot = useSafarStore.getState().serializeWorkspaceState();

  const intent: UserIntent = {
    intentId: `int_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`,
    sessionId: snapshot.sessionId,
    turnId,
    stateRevision: snapshot.stateRevision,
    timestamp: new Date().toISOString(),
    type,
    payload,
  };

  store.appendLog({
    direction: 'out',
    label: type,
    detail: `turn=${turnId} rev=${snapshot.stateRevision}`,
  });

  if (type === 'user.turn.cancel') {
    clearMockTimers();
    wsClient?.sendCancelTurn(String(payload.turnId ?? turnId));
    if (safarApiClient) {
      void safarApiClient.cancelTurn(intent.sessionId, String(payload.turnId ?? turnId));
    }
    await processIntentWithMockBackend(intent, snapshot);
    return intent;
  }

  // Record user message turn immediately for voice/chat responsiveness
  if (isTurnStarter) {
    const text = String(payload.text ?? '').trim();
    if (text) {
      store.appendTurn({
        id: `u_${Date.now()}`,
        role: 'user',
        text,
        timestamp: new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' }),
        source: type === 'user.voice' ? 'voice' : 'text',
      });
    }
  }

  // Dispatch to real WS -> real REST -> Mock Event Provider
  if (wsClient && wsClient.sendIntent(intent, snapshot)) {
    return intent;
  }
  if (safarApiClient) {
    const res = await safarApiClient.sendIntent(intent, snapshot);
    if (res.ok) return intent;
  }

  const targetMsgId = await processIntentWithMockBackend(intent, snapshot);

  // [TEMP LOCAL LLM TEST — START]
  if (USE_LOCAL_LLM_TEST && isTurnStarter && targetMsgId) {
    const text = String(payload.text ?? '').trim();
    if (text) {
      void fetchLocalLlamaReply({
        message: text,
        source: type === 'user.voice' ? 'voice' : 'chat',
        history: priorHistory,
        turnId,
        sessionId: intent.sessionId,
        stateRevision: intent.stateRevision,
      }).then(async (llm) => {
        if (!llm) return;
        // Forward any allowlisted AgentEvents emitted by `agent/llama.py` tool calls
        if (llm.events && llm.events.length > 0) {
          await dispatchEventBatch(llm.events);
        }
        useSafarStore.getState().updateTurn(targetMsgId, {
          text: llm.reply,
          meta: `${llm.model}${llm.latencyMs ? ` (${llm.latencyMs}ms)` : ''}${
            llm.events?.length ? ` · ${llm.events.length} tool` : ''
          }`,
        });
        options?.onLocalReply?.(llm.reply);
      });
    }
  }
  // [TEMP LOCAL LLM TEST — END]

  return intent;
}
