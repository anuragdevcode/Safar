import { useState } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { Bug, Play, Send, Trash2, X, StopCircle, AlertTriangle } from 'lucide-react';
import { useSafarStore } from '../store/useSafarStore';
import { listRegisteredUiActions, runUiAction } from '../actions/uiActionRegistry';
import { dispatchAgentEvent, dispatchEventBatch } from '../services/eventDispatcher';
import {
  buildDynamicDestinationDemoEvents,
  buildScriptedJourneyEvents,
} from '../services/mockBackend';
import { emitUserIntent } from '../services/intentRouter';

/**
 * Development-only Event & State Testing Panel.
 * Lets engineers dispatch raw JSON events, run a full scripted journey with zero
 * manual clicking, test interruption/error/recovery, and inspect the live serialized
 * workspace state snapshot sent to future AI backends.
 */
export function DevEventPanel() {
  const show = useSafarStore((s) => s.ui.showDevPanel);
  const patchUi = useSafarStore((s) => s.patchUi);
  const agent = useSafarStore((s) => s.agent);
  const eventLog = useSafarStore((s) => s.ui.eventLog);
  const clearLog = useSafarStore((s) => s.clearLog);
  const serializeWorkspaceState = useSafarStore((s) => s.serializeWorkspaceState);

  const [tab, setTab] = useState<'actions' | 'json' | 'state' | 'log'>('actions');
  const [rawJson, setRawJson] = useState(() =>
    JSON.stringify(
      {
        eventId: 'evt_dev_sample_1',
        sessionId: '*',
        timestamp: new Date().toISOString(),
        source: 'dev-panel',
        type: 'agent.action',
        action: 'highlightLocation',
        payload: { targetId: 'exp-kunjapuri', durationMs: 3000 },
      },
      null,
      2
    )
  );
  const [jsonStatus, setJsonStatus] = useState<string | null>(null);
  const [runningScript, setRunningScript] = useState(false);

  const actions = listRegisteredUiActions();

  const handleRunScript = async (builder: (sid: string) => unknown[] = buildScriptedJourneyEvents) => {
    setRunningScript(true);
    const events = builder(agent.sessionId);
    for (const evt of events) {
      await dispatchAgentEvent(evt);
      await new Promise((r) => window.setTimeout(r, 220));
    }
    setRunningScript(false);
  };

  const handleDispatchRaw = async () => {
    try {
      const parsed = JSON.parse(rawJson) as unknown;
      const res = Array.isArray(parsed)
        ? await dispatchEventBatch(parsed)
        : [await dispatchAgentEvent(parsed)];
      const rejected = res.filter((r) => !r.accepted);
      setJsonStatus(
        rejected.length === 0
          ? `Accepted ${res.length} event(s).`
          : `Rejected: ${rejected.map((r) => r.reason).join(' | ')}`
      );
    } catch (err) {
      setJsonStatus(`Invalid JSON: ${err instanceof Error ? err.message : 'parse error'}`);
    }
  };

  return (
    <>
      {/* Subtle bottom-right dev trigger button (clears left sidebar Saved/Profile row) */}
      <button
        type="button"
        onClick={() => patchUi({ showDevPanel: !show })}
        aria-label="Toggle developer event testing panel"
        className="no-print safar-glass fixed bottom-4 right-4 z-[var(--z-popover)] hidden lg:inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-full)] px-3 text-[0.72rem] font-semibold text-[var(--color-ink)] hover:bg-[var(--color-accent)]"
      >
        <Bug className="h-3.5 w-3.5" aria-hidden="true" />
        <span>Events</span>
        <span className="font-meta text-[var(--color-muted)]">r{agent.stateRevision}</span>
      </button>

      <AnimatePresence>
        {show && (
          <motion.aside
            initial={{ opacity: 0, x: 24 }}
            animate={{ opacity: 1, x: 0 }}
            exit={{ opacity: 0, x: 24 }}
            transition={{ duration: 0.22 }}
            aria-label="Developer event testing panel"
            className="no-print safar-glass-strong fixed bottom-14 right-4 z-[var(--z-modal)] flex h-[540px] max-h-[75dvh] w-[420px] max-w-[92vw] flex-col overflow-hidden rounded-[var(--radius-xl)]"
          >
            <div className="flex items-center justify-between border-b border-[var(--color-border)] px-4 py-2.5">
              <div>
                <p className="text-[0.875rem] font-semibold text-[var(--color-ink)]">
                  Agent Event Console
                </p>
                <p className="font-meta text-[0.6875rem] text-[var(--color-ink-secondary)]">
                  {agent.provider} provider, status: {agent.status}, rev {agent.stateRevision}
                </p>
              </div>
              <button
                type="button"
                onClick={() => patchUi({ showDevPanel: false })}
                aria-label="Close event panel"
                className="inline-flex h-7 w-7 items-center justify-center rounded-[var(--radius-sm)] text-[var(--color-muted)] hover:bg-[var(--color-surface)] hover:text-[var(--color-ink)]"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>

            <div className="flex gap-1 border-b border-[var(--color-border)] bg-[var(--color-surface)]/70 px-2 py-1.5">
              {(['actions', 'json', 'state', 'log'] as const).map((t) => (
                <button
                  key={t}
                  type="button"
                  onClick={() => setTab(t)}
                  className={`h-7 flex-1 rounded-[var(--radius-sm)] text-[0.75rem] font-semibold capitalize ${
                    tab === t
                      ? 'bg-[var(--color-accent)] text-[var(--color-accent-ink)]'
                      : 'text-[var(--color-ink-secondary)] hover:text-[var(--color-ink)]'
                  }`}
                >
                  {t}
                </button>
              ))}
            </div>

            <div className="flex-1 overflow-y-auto p-3.5 safar-scroll text-[0.78rem]">
              {tab === 'actions' && (
                <div className="space-y-3">
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      disabled={runningScript}
                      onClick={() => void handleRunScript(buildScriptedJourneyEvents)}
                      className="inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-sm)] bg-[var(--color-accent)] px-3 font-semibold text-[var(--color-accent-ink)] disabled:opacity-50"
                    >
                      <Play className="h-3.5 w-3.5" aria-hidden="true" />
                      {runningScript ? 'Playing...' : 'Run scripted journey'}
                    </button>
                    <button
                      type="button"
                      disabled={runningScript}
                      onClick={() => void handleRunScript(buildDynamicDestinationDemoEvents)}
                      className="inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-sm)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] px-2.5 font-medium text-[var(--color-ink)] disabled:opacity-50 hover:border-[var(--color-ink)]"
                    >
                      Dynamic Kyoto demo
                    </button>
                    <button
                      type="button"
                      onClick={() => void emitUserIntent('user.turn.cancel')}
                      className="inline-flex h-8 items-center gap-1 rounded-[var(--radius-sm)] border border-[var(--color-border-strong)] bg-[var(--color-canvas)] px-2.5 font-medium text-[var(--color-ink)]"
                    >
                      <StopCircle className="h-3.5 w-3.5" aria-hidden="true" />
                      Interrupt
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        void dispatchAgentEvent({
                          eventId: `evt_err_${Date.now()}`,
                          sessionId: '*',
                          timestamp: new Date().toISOString(),
                          source: 'dev-panel',
                          type: 'agent.error',
                          code: 'PROVIDER_TIMEOUT',
                          message: 'Simulated backend timeout. Retry or continue editing locally.',
                          retryable: true,
                        })
                      }
                      className="inline-flex h-8 items-center gap-1 rounded-[var(--radius-sm)] border border-[var(--color-danger)]/40 bg-[var(--color-danger-soft)] px-2.5 font-medium text-[var(--color-danger-text)]"
                    >
                      <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                      Error
                    </button>
                  </div>

                  <div className="grid grid-cols-2 gap-1.5">
                    <button
                      type="button"
                      onClick={() =>
                        void runUiAction('setDestination', { destinationId: 'jaipur', phase: 'discovery' }, 'dev-panel')
                      }
                      className="rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-canvas)] px-2.5 py-1.5 text-left font-medium hover:border-[var(--color-ink)]"
                    >
                      setDestination(jaipur)
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        void runUiAction('showTransportOptions', { selectedMode: 'flight', status: 'success' }, 'dev-panel')
                      }
                      className="rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-canvas)] px-2.5 py-1.5 text-left font-medium hover:border-[var(--color-ink)]"
                    >
                      transport(flight)
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        void runUiAction('showHotels', { selectedStyle: 'camp', status: 'success' }, 'dev-panel')
                      }
                      className="rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-canvas)] px-2.5 py-1.5 text-left font-medium hover:border-[var(--color-ink)]"
                    >
                      showHotels(camp)
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        void runUiAction('generateItineraryView', { view: 'itinerary' }, 'dev-panel')
                      }
                      className="rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-canvas)] px-2.5 py-1.5 text-left font-medium hover:border-[var(--color-ink)]"
                    >
                      generateItineraryView()
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        void runUiAction('focusMap', { mode: 'corridor', showMapView: true }, 'dev-panel')
                      }
                      className="rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-canvas)] px-2.5 py-1.5 text-left font-medium hover:border-[var(--color-ink)]"
                    >
                      focusMap(full)
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        void dispatchAgentEvent({
                          eventId: `evt_bad_${Date.now()}`,
                          sessionId: '*',
                          timestamp: new Date().toISOString(),
                          source: 'dev-panel',
                          type: 'agent.action',
                          action: 'executeArbitraryJs',
                          payload: { code: 'alert(1)' },
                        })
                      }
                      className="rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-surface)] px-2.5 py-1.5 text-left font-medium hover:border-[var(--color-danger)]"
                    >
                      Test blocked action
                    </button>
                  </div>

                  <div className="border-t border-[var(--color-border)] pt-2.5">
                    <p className="mb-1.5 font-semibold text-[var(--color-ink)]">
                      Registered actions ({actions.length})
                    </p>
                    <ul className="space-y-1 text-[0.72rem] text-[var(--color-ink-secondary)]">
                      {actions.map((a) => (
                        <li key={a.name}>
                          <code className="font-semibold text-[var(--color-ink)]">{a.name}()</code>{' '}
                          {a.requiresUserConfirmation ? '(requires confirm) ' : ''}
                          : {a.description}
                        </li>
                      ))}
                    </ul>
                  </div>
                </div>
              )}

              {tab === 'json' && (
                <div className="space-y-2.5">
                  <textarea
                    value={rawJson}
                    onChange={(e) => setRawJson(e.target.value)}
                    rows={13}
                    aria-label="Raw JSON AgentEvent payload"
                    className="w-full rounded-[var(--radius-md)] border border-[var(--color-border-strong)] bg-[var(--color-canvas)] p-2.5 font-mono text-[0.72rem]"
                  />
                  <div className="flex items-center justify-between gap-2">
                    <button
                      type="button"
                      onClick={() => void handleDispatchRaw()}
                      className="inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-sm)] bg-[var(--color-accent)] px-3 font-semibold text-[var(--color-accent-ink)]"
                    >
                      <Send className="h-3.5 w-3.5" aria-hidden="true" />
                      Dispatch event
                    </button>
                    {jsonStatus && (
                      <span className="text-[0.72rem] text-[var(--color-ink-secondary)]">{jsonStatus}</span>
                    )}
                  </div>
                </div>
              )}

              {tab === 'state' && (
                <pre className="whitespace-pre-wrap break-words rounded-[var(--radius-md)] bg-[var(--color-surface)] p-2.5 font-mono text-[0.7rem] text-[var(--color-ink)]">
                  {JSON.stringify(serializeWorkspaceState(), null, 2)}
                </pre>
              )}

              {tab === 'log' && (
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-[var(--color-ink)]">{eventLog.length} entries</span>
                    <button
                      type="button"
                      onClick={clearLog}
                      className="inline-flex items-center gap-1 text-[0.72rem] text-[var(--color-ink-secondary)] hover:text-[var(--color-ink)]"
                    >
                      <Trash2 className="h-3 w-3" aria-hidden="true" />
                      Clear
                    </button>
                  </div>
                  {eventLog.length === 0 ? (
                    <p className="text-[var(--color-ink-secondary)]">No events recorded yet.</p>
                  ) : (
                    <ul className="space-y-1.5">
                      {eventLog.map((entry) => (
                        <li
                          key={entry.id}
                          className="rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-canvas)] px-2.5 py-1.5"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span
                              className={`font-semibold ${
                                entry.direction === 'error'
                                  ? 'text-[var(--color-danger-text)]'
                                  : entry.direction === 'dropped'
                                    ? 'text-[var(--color-warning)]'
                                    : entry.direction === 'out'
                                      ? 'text-[var(--color-forest-text)]'
                                      : 'text-[var(--color-ink)]'
                              }`}
                            >
                              [{entry.direction}] {entry.label}
                            </span>
                            <span className="font-meta text-[0.68rem] text-[var(--color-muted)]">
                              {entry.timestamp}
                            </span>
                          </div>
                          {entry.detail && (
                            <p className="mt-0.5 text-[0.7rem] text-[var(--color-ink-secondary)]">
                              {entry.detail}
                            </p>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </div>
          </motion.aside>
        )}
      </AnimatePresence>
    </>
  );
}
