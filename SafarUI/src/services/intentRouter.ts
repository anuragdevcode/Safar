import type { UserIntent } from '../schemas/events';
import { useSafarStore } from '../store/useSafarStore';
import { safarApiClient as api } from './apiClient';
import { createConfiguredWsClient, type SafarWsClient } from './wsClient';
import { configureSpeech } from './sarvam';

let ws: SafarWsClient | null = null;
let ready: Promise<boolean> | undefined;
let unsubscribe: (() => void) | undefined;
let stopped = false;
const current = useSafarStore.getState;

function failure(message: string) {
  current().patchUi({ errorBanner: message });
  current().patchAgent({ isResearching: false, status: 'error_recovery', error: message });
  if (current().booking.status === 'loading') current().patchBooking({ status: 'error', error: message });
}

async function connect() {
  const session = await api.createSession(current().serializeWorkspaceState());
  if (stopped || !session.data) {
    ready = undefined;
    if (!stopped) failure('Cannot reach Safar. Check the backend connection and try again.');
    return false;
  }
  const { sessionId, sarvam } = session.data;
  configureSpeech(sarvam, sessionId);
  ws = createConfiguredWsClient(sessionId);
  current().patchAgent({ sessionId, provider: ws ? 'ws' : 'rest', connectionStatus: 'connected' });
  ws?.connect();

  const initial = current();
  let hydratingWorkspace = false;
  // Workspace hydration is optional background data; never block session/voice readiness on it.
  void api.workspace().then((result) => {
    if (stopped || !result.data) return;
    const { profile, trips } = result.data;
    hydratingWorkspace = true;
    try {
      if (profile && current().preferences.profile === initial.preferences.profile) current().updateProfile(profile);
      if (current().ui.savedTrips === initial.ui.savedTrips) {
        const ids = new Set(trips.map(t => t.id));
        current().patchUi({ savedTrips: [...trips, ...initial.ui.savedTrips.filter(t => !ids.has(t.id))] });
      }
    } finally {
      hydratingWorkspace = false;
    }
  });
  let profileTimer = 0;
  let snapshotTimer = 0;
  const off = useSafarStore.subscribe((next, prev) => {
    if (hydratingWorkspace) return;
    if (next.preferences.profile !== prev.preferences.profile) {
      window.clearTimeout(profileTimer);
      profileTimer = window.setTimeout(async () => {
        if (!(await api.saveProfile(current().preferences.profile)).ok) failure('Profile changes are saved on this device only.');
      }, 350);
    }
    if (next.ui.savedTrips !== prev.ui.savedTrips) {
      for (const trip of next.ui.savedTrips) {
        if (!prev.ui.savedTrips.includes(trip)) {
          void api.saveTrip(trip).then(res => { if (!res.ok) failure('This trip was saved on this device only.'); });
        }
      }
      for (const trip of prev.ui.savedTrips) {
        if (!next.ui.savedTrips.some(t => t.id === trip.id)) {
          void api.deleteTrip(trip.id).then(res => { if (!res.ok) failure('Could not remove the server copy.'); });
        }
      }
    }
    if (next.trip !== prev.trip) {
      window.clearTimeout(snapshotTimer);
      snapshotTimer = window.setTimeout(() => void api.syncSnapshot(current().serializeWorkspaceState()), 500);
    }
  });
  unsubscribe = () => { off(); window.clearTimeout(profileTimer); window.clearTimeout(snapshotTimer); };
  return true;
}

export function initRealtimeTransport() {
  stopped = false;
  return ready ??= connect();
}

export function disposeRealtimeTransport() {
  stopped = true;
  unsubscribe?.();
  ws?.disconnect();
  ws = null;
  // React StrictMode immediately re-mounts the app during development.
  queueMicrotask(() => { if (stopped) ready = undefined; });
}

export async function emitUserIntent(type: UserIntent['type'], payload: Record<string, unknown> = {}) {
  const store = current();
  if (type === 'user.turn.cancel') {
    const turnId = store.agent.activeTurnId;
    if (turnId) {
      store.cancelTurn(turnId, 'Stopped. Your changes are still here.');
      if (!ws?.sendCancelTurn(turnId)) void api.cancelTurn(store.agent.sessionId, turnId);
    }
    return;
  }

  const turnId = store.startTurn();
  const chat = type === 'user.voice' || type === 'user.message';
  if (chat) {
    store.patchAgent({ status: 'understanding', isResearching: false });
    store.appendTurn({
      id: 'u_' + turnId, role: 'user', text: String(payload.text).slice(0, 2000),
      timestamp: new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' }),
      source: type === 'user.voice' ? 'voice' : 'text',
    });
  }
  if (!(await (ready ??= connect())) || current().agent.activeTurnId !== turnId) return;
  const snapshot = current().serializeWorkspaceState();
  if (chat) snapshot.recentConversation.pop();
  const intent: UserIntent = {
    intentId: 'int_' + turnId, sessionId: snapshot.sessionId, turnId,
    stateRevision: snapshot.stateRevision, timestamp: new Date().toISOString(), type, payload,
  };
  store.appendLog({ direction: 'out', label: type, detail: 'turn=' + turnId });
  if (ws?.sendIntent(intent, snapshot)) return;
  const res = await api.sendIntent(intent, snapshot);
  if (!res.ok && current().agent.activeTurnId === turnId) {
    if (res.status === 404 || res.status === 401) {
      disposeRealtimeTransport();
      ready = undefined;
      initRealtimeTransport();
    }
    failure('Safar could not process this request. Try again.');
  }
}
