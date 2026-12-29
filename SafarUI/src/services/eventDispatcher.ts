import { AgentEventSchema, type AgentEvent } from '../schemas/events';
import { executeUiAction } from '../actions/uiActionRegistry';
import { applyServerAction, useSafarStore } from '../store/useSafarStore';

export interface DispatchResult {
  accepted: boolean;
  reason?: string;
  event?: AgentEvent;
}

const activeMessageBuffers = new Map<string, string>();

/** Clear in-memory streaming delta buffers when resetting/logging out a user session. */
export function resetEventDispatcherState(): void {
  activeMessageBuffers.clear();
}

/**
 * Centralized Agent Event Dispatcher.
 * Every backend event — whether from WebSocket, REST SSE, mockBackend,
 * or the dev-only Event Testing Panel — passes through this exact gate:
 *   1. Zod schema validation
 *   2. Duplicate eventId suppression
 *   3. sessionId verification
 *   4. Cancelled turn & stale stateRevision rejection
 *   5. Safe execution against the allowlisted UI Action Registry
 */
export async function dispatchAgentEvent(rawEvent: unknown): Promise<DispatchResult> {
  const store = useSafarStore.getState();

  const parsed = AgentEventSchema.safeParse(rawEvent);
  if (!parsed.success) {
    const reason = parsed.error.issues
      .map((i) => `${i.path.join('.') || 'root'} ${i.message}`)
      .join('; ');
    store.appendLog({
      direction: 'error',
      label: 'Rejected invalid event',
      detail: reason,
    });
    return { accepted: false, reason };
  }

  const event = parsed.data;

  // 1. Deduplicate eventId
  if (store.agent.processedEventIds.includes(event.eventId)) {
    store.appendLog({
      direction: 'dropped',
      label: `Duplicate ${event.type}`,
      detail: `eventId=${event.eventId}`,
    });
    return { accepted: false, reason: 'duplicate_event_id', event };
  }

  // 2. Verify session match (allow wildcard "*" solely for dev scripts / mock replay)
  if (event.sessionId !== '*' && event.sessionId !== store.agent.sessionId) {
    store.appendLog({
      direction: 'dropped',
      label: `Session mismatch ${event.type}`,
      detail: `expected=${store.agent.sessionId} got=${event.sessionId}`,
    });
    return { accepted: false, reason: 'session_mismatch', event };
  }

  // 3. Reject events belonging to a cancelled turn (except agent.cancelled itself)
  if (
    event.turnId &&
    event.type !== 'agent.cancelled' &&
    store.agent.cancelledTurnIds.includes(event.turnId)
  ) {
    store.appendLog({
      direction: 'dropped',
      label: `Cancelled turn ${event.type}`,
      detail: `turnId=${event.turnId}`,
    });
    return { accepted: false, reason: 'turn_cancelled', event };
  }

  // 4. Reject stale state revision when explicitly enforced by backend
  if (
    event.enforceRevision &&
    event.stateRevision !== undefined &&
    event.stateRevision < store.agent.stateRevision
  ) {
    store.appendLog({
      direction: 'dropped',
      label: `Stale revision ${event.type}`,
      detail: `event=${event.stateRevision} current=${store.agent.stateRevision}`,
    });
    return { accepted: false, reason: 'stale_revision', event };
  }

  if (event.enforceRevision && event.turnId && event.turnId !== store.agent.activeTurnId) {
    return { accepted: false, reason: 'superseded_turn', event };
  }
  store.recordEventId(event.eventId);
  store.appendLog({
    direction: 'in',
    label: event.type === 'agent.action' ? `agent.action:${event.action}` : event.type,
    detail: `turn=${event.turnId ?? 'none'} source=${event.source}`,
  });

  // 5. Route event cleanly to store slices or validated UI Action Registry
  switch (event.type) {
    case 'agent.status': {
      store.patchAgent({
        status: event.status,
        ...(event.message !== undefined ? { statusMessage: event.message } : {}),
        ...(event.isResearching !== undefined ? { isResearching: event.isResearching } : {}),
        ...(event.status !== 'error_recovery' ? { error: null } : {}),
      });
      return { accepted: true, event };
    }

    case 'agent.transcript': {
      store.patchAgent({
        liveTranscript: event.isFinal ? '' : event.text,
        status: event.isFinal ? 'understanding' : 'listening',
      });
      return { accepted: true, event };
    }

    case 'agent.message.delta': {
      if (!activeMessageBuffers.has(event.messageId)) activeMessageBuffers.clear();
      const prev = activeMessageBuffers.get(event.messageId) ?? '';
      const next = prev + event.delta;
      activeMessageBuffers.set(event.messageId, next);

      const exists = store.conversation.turns.some((t) => t.id === event.messageId);
      if (exists) {
        store.updateTurn(event.messageId, { text: next });
      } else {
        store.appendTurn({
          id: event.messageId,
          role: 'safar',
          text: next,
          timestamp: new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' }),
        });
      }
      store.patchAgent({ status: 'speaking' });
      return { accepted: true, event };
    }

    case 'agent.message.complete': {
      activeMessageBuffers.delete(event.messageId);
      const exists = store.conversation.turns.some((t) => t.id === event.messageId);
      if (exists) {
        store.updateTurn(event.messageId, {
          text: event.text,
          ...(event.meta ? { meta: event.meta } : {}),
        });
      } else {
        store.appendTurn({
          id: event.messageId,
          role: 'safar',
          text: event.text,
          timestamp: new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' }),
          ...(event.meta ? { meta: event.meta } : {}),
        });
      }
      if (event.source === 'agent') {
        window.dispatchEvent(new CustomEvent('safar:reply', { detail: { text: event.text, turnId: event.turnId } }));
      }
      if (event.quickPrompts) {
        store.setQuickPrompts(event.quickPrompts);
      }
      store.patchAgent({
        status: store.ui.pendingConfirmation ? 'awaiting_confirmation' : 'idle',
        statusMessage: '',
      });
      return { accepted: true, event };
    }

    case 'agent.action': {
      const run = () => executeUiAction(event.action, event.payload, event.source);
      const res = await (event.enforceRevision && event.turnId ? applyServerAction(event.turnId, run, !!event.originIntent && !['user.voice', 'user.message'].includes(event.originIntent)) : run());
      if (!res.ok) {
        return { accepted: false, reason: res.error, event };
      }
      return { accepted: true, event };
    }

    case 'agent.confirmation.requested': {
      const res = await executeUiAction(
        'requestUserConfirmation',
        { confirmation: event.confirmation },
        event.source
      );
      return { accepted: res.ok, reason: res.error, event };
    }

    case 'agent.preview.resolved': {
      if (event.confirmationId !== store.ui.pendingConfirmation?.id || event.approved !== Boolean(event.reference)) {
        return { accepted: false, reason: 'preview_mismatch', event };
      }
      store.clearConfirmation();
      store.patchBooking(event.approved
        ? { status: 'confirmed', bookingRef: event.reference, confirmedAt: event.timestamp, error: null }
        : { status: 'idle', preview: null, bookingRef: null, confirmedAt: null });
      return { accepted: true, event };
    }

    case 'agent.cancelled': {
      activeMessageBuffers.clear();
      store.cancelTurn(event.turnId, event.reason ?? 'Cancelled.');
      return { accepted: true, event };
    }

    case 'agent.error': {
      activeMessageBuffers.clear();
      store.patchAgent({
        status: 'error_recovery',
        error: event.message,
        isResearching: false,
      });
      if (store.booking.status === 'loading' || event.code === 'preview_expired') {
        store.clearConfirmation();
        store.patchBooking({ status: 'error', error: event.message, preview: null });
      }
      store.patchUi({ errorBanner: event.message });
      return { accepted: true, event };
    }
  }
}

export async function dispatchEventBatch(rawEvents: unknown[]): Promise<DispatchResult[]> {
  const results: DispatchResult[] = [];
  for (const evt of rawEvents) {
    results.push(await dispatchAgentEvent(evt));
  }
  return results;
}
