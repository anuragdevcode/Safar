import type { UserIntent } from '../schemas/events';
import { useSafarStore } from '../store/useSafarStore';
import { safarApiClient as api } from './apiClient';
import { createConfiguredWsClient, type SafarWsClient } from './wsClient';
import { configureSpeech } from './sarvam';

let ws: SafarWsClient | null = null;
let ready: Promise<boolean> | undefined;
let unsubscribe: (() => void) | undefined;
let stopped = false;
let connectionEpoch = 0;
const current = useSafarStore.getState;

function failure(message: string) {
  current().patchUi({ errorBanner: message });
  current().patchAgent({ isResearching: false, status: 'error_recovery', error: message });
  if (current().booking.status === 'loading') current().patchBooking({ status: 'error', error: message });
}

function backgroundWarning(message: string) {
  current().patchUi({ errorBanner: message });
}

async function connect() {
  const epoch = ++connectionEpoch;
  const session = await api.createSession(current().serializeWorkspaceState());
  if (stopped || epoch !== connectionEpoch || !session.data) {
    if (epoch === connectionEpoch) ready = undefined;
    if (!stopped && epoch === connectionEpoch) failure('Cannot reach Safar. Check the backend connection and try again.');
    return false;
  }
  const { sessionId, sarvam } = session.data;
  configureSpeech(sarvam, sessionId);
  ws = createConfiguredWsClient(sessionId);
  current().patchAgent({ sessionId, provider: ws ? 'ws' : 'rest', connectionStatus: 'connected' });
  ws?.connect();

  const initial = current();
  const initialTripIds = new Set(initial.ui.savedTrips.map(t => t.id));
  const localDeletedIds = new Set<string>();
  let hydratingWorkspace = false;
  // Workspace hydration is optional background data; never block session/voice readiness on it.
  void api.workspace().then((result) => {
    if (stopped || epoch !== connectionEpoch || !result.data) return;
    const { profile, trips } = result.data;
    hydratingWorkspace = true;
    try {
      if (profile && current().preferences.profile === initial.preferences.profile) current().updateProfile(profile);
      const localTrips = current().ui.savedTrips;
      const localById = new Map(localTrips.map(t => [t.id, t]));
      const mergedServer = trips
        .filter(t => !localDeletedIds.has(t.id))
        .map(t => {
          const local = localById.get(t.id);
          // Preserve edits made locally while hydration was in flight.
          return local && local !== initial.ui.savedTrips.find(i => i.id === t.id) ? local : t;
        });
      const serverIds = new Set(mergedServer.map(t => t.id));
      const extras = localTrips.filter(t => !serverIds.has(t.id) && (initialTripIds.has(t.id) || !trips.some(s => s.id === t.id)));
      current().patchUi({ savedTrips: [...mergedServer, ...extras] });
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
        if (!(await api.saveProfile(current().preferences.profile)).ok) backgroundWarning('Profile changes are saved on this device only.');
      }, 350);
    }
    if (next.ui.savedTrips !== prev.ui.savedTrips) {
      for (const trip of next.ui.savedTrips) {
        if (!prev.ui.savedTrips.includes(trip)) {
          localDeletedIds.delete(trip.id);
          void api.saveTrip(trip).then(res => { if (!res.ok) backgroundWarning('This trip was saved on this device only.'); });
        }
      }
      for (const trip of prev.ui.savedTrips) {
        if (!next.ui.savedTrips.some(t => t.id === trip.id)) {
          localDeletedIds.add(trip.id);
          void api.deleteTrip(trip.id).then(res => { if (!res.ok) backgroundWarning('Could not remove the server copy.'); });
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
  unsubscribe = undefined;
  ws?.disconnect();
  ws = null;
  // React StrictMode immediately re-mounts the app during development.
  queueMicrotask(() => { if (stopped) ready = undefined; });
}

/** Hard-reset transport on logout/401 so in-flight workspace/session responses cannot bleed into the next user. */
export function resetRealtimeTransport() {
  connectionEpoch += 1;
  ready = undefined;
  disposeRealtimeTransport();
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

  const chat = type === 'user.voice' || type === 'user.message';
  const cleanText = chat ? (typeof payload.text === 'string' ? payload.text.trim().slice(0, 2000) : '') : '';
  if (chat && !cleanText) return;
  const turnId = store.startTurn();
  if (chat) {
    store.patchAgent({ status: 'understanding', isResearching: false });
    store.appendTurn({
      id: 'u_' + turnId, role: 'user', text: cleanText,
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
    if (res.status === 404) {
      disposeRealtimeTransport();
      ready = undefined;
      void initRealtimeTransport();
    }
    if (res.status !== 401) {
      failure('Safar could not process this request. Try again.');
    }
  }
}
