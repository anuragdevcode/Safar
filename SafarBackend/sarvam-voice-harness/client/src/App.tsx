import { useState, type FormEvent } from 'react';
import { useVoiceHarness } from './hooks/useVoiceHarness';

const STATE_CLASS = {
  IDLE: 'pill',
  LISTENING: 'pill pill-green',
  THINKING: 'pill pill-blue',
  SPEAKING: 'pill pill-gold',
} as const;

const JOB_STATUS_CLASS = {
  queued: 'pill pill-blue',
  running: 'pill pill-gold',
  completed: 'pill pill-green',
  failed: 'pill pill-red',
} as const;

const QUICK_PROMPTS = [
  { label: 'Incomplete ("Um, so...")', text: 'Um, so...' },
  { label: 'Quick reply', text: 'Hey, what can you do?' },
  {
    label: 'Delegate deep work (Kyoto)',
    text: 'Plan a 5-day Kyoto itinerary under ₹90,000 with flights and hotels',
  },
  {
    label: 'Delegate deep work (Rishikesh)',
    text: 'Compare budgets and plan a 4-day Rishikesh trip with rafting',
  },
];

export default function App() {
  const {
    connected,
    sessionId,
    state,
    micActive,
    micLevel,
    interimTranscript,
    transcript,
    jobs,
    telemetry,
    eventLog,
    error,
    toggleMic,
    sendText,
    interrupt,
    reset,
  } = useVoiceHarness();

  const [draft, setDraft] = useState('');

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!draft.trim()) return;
    sendText(draft);
    setDraft('');
  };

  const canInterrupt = state === 'THINKING' || state === 'SPEAKING';

  return (
    <div className="harness-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">
            S
          </div>
          <div>
            <h1>Sarvam Dual-Brain Voice Harness</h1>
            <p className="brand-sub">
              saaras:v4 · sarvam-prism · sarvam-105b-conversations · bulbul:v4-flash · sarvam-105b
            </p>
          </div>
        </div>

        <div className="topbar-meta">
          <span className={connected ? 'pill pill-green' : 'pill pill-red'}>
            <span className="dot" />
            {connected ? sessionId || 'CONNECTED' : 'OFFLINE'}
          </span>
          <span className={telemetry?.mockMode ? 'pill pill-gold' : 'pill pill-blue'}>
            {telemetry?.mockMode ? 'MOCK MODE' : 'LIVE SARVAM'}
          </span>
          <span className={STATE_CLASS[state]}>
            <span className="dot" />
            {state}
          </span>
        </div>
      </header>

      <div className="split-grid">
        {/* Left Pane: Live Voice Console & Conversation */}
        <section className="pane pane-left">
          <div className="voice-controls">
            <button
              type="button"
              onClick={() => void toggleMic()}
              className={`mic-btn ${micActive ? 'active' : ''}`}
            >
              {micActive ? 'Stop mic' : 'Start mic'}
            </button>

            <div className="meter-wrap">
              <div className="meter-track">
                <div
                  className="meter-fill"
                  style={{ width: `${Math.round(micLevel * 100)}%` }}
                />
              </div>
              <div className="meter-caption">
                <span>16kHz PCM · {micActive ? 'streaming' : 'idle'}</span>
                <span>turn #{telemetry?.activeTurnId ?? 0}</span>
              </div>
            </div>

            <button
              type="button"
              onClick={interrupt}
              disabled={!canInterrupt}
              className="btn-secondary btn-danger"
            >
              Interrupt
            </button>
            <button type="button" onClick={reset} className="btn-secondary">
              Reset
            </button>
          </div>

          {error && <div className="error-bar">{error}</div>}

          <div className="transcript-scroll">
            {transcript.length === 0 && !interimTranscript && (
              <div className="empty-state">
                Start the mic or use a quick prompt below to test{' '}
                <strong>CONTINUE_LISTENING</strong>, <strong>QUICK_REPLY</strong>,{' '}
                <strong>DELEGATE_DEEP_WORK</strong> (non-blocking background job + idle-turn
                announcement), and instant <strong>barge-in</strong>.
              </div>
            )}

            {transcript.map((entry) => {
              if (entry.role === 'system') {
                return (
                  <div key={entry.id} className="msg msg-system">
                    {entry.text}
                  </div>
                );
              }
              return (
                <article
                  key={entry.id}
                  className={`msg ${
                    entry.role === 'user' ? 'msg-user' : 'msg-assistant'
                  } ${entry.aborted ? 'aborted' : ''}`}
                >
                  <div className="msg-meta">
                    <span>{entry.role === 'user' ? 'YOU' : 'ASSISTANT'}</span>
                    {entry.turnId !== undefined && <span>turn #{entry.turnId}</span>}
                    {entry.mode && <span>{entry.mode}</span>}
                    {entry.gate && <span>gate: {entry.gate}</span>}
                    {entry.aborted && <span style={{ color: 'var(--red)' }}>ABORTED</span>}
                    <span>{entry.timestamp}</span>
                  </div>
                  <div>{entry.text || '...'}</div>
                </article>
              );
            })}

            {interimTranscript && (
              <article className="msg msg-user" style={{ opacity: 0.65 }}>
                <div className="msg-meta">
                  <span>INTERIM ASR</span>
                </div>
                <div>{interimTranscript}</div>
              </article>
            )}
          </div>

          <div className="composer">
            <div className="chip-row">
              {QUICK_PROMPTS.map((item) => (
                <button
                  key={item.label}
                  type="button"
                  onClick={() => sendText(item.text)}
                  className="chip"
                >
                  {item.label}
                </button>
              ))}
            </div>

            <form onSubmit={onSubmit} className="composer-form">
              <input
                type="text"
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                placeholder="Type an utterance to simulate saaras:v4 final transcript (or interrupt mid-speech)..."
                className="composer-input"
              />
              <button type="submit" className="send-btn">
                Send
              </button>
            </form>
          </div>
        </section>

        {/* Right Pane: Observability, Gate Probabilities, Async Jobs & Event Stream */}
        <aside className="pane pane-right">
          <section className="panel">
            <div className="panel-header">
              <h2 className="panel-title">Latency &amp; Turn Telemetry</h2>
              <span className="brand-sub">
                {telemetry?.queuedInjectionCount
                  ? `${telemetry.queuedInjectionCount} pending idle injection`
                  : 'queue clear'}
              </span>
            </div>
            <div className="metrics-grid">
              <div className="metric">
                <div className="metric-label">TTFT</div>
                <div className="metric-val">
                  {telemetry?.lastTtftMs !== undefined ? `${telemetry.lastTtftMs}ms` : '—'}
                </div>
              </div>
              <div className="metric">
                <div className="metric-label">TTFA</div>
                <div className="metric-val">
                  {telemetry?.lastTtfaMs !== undefined ? `${telemetry.lastTtfaMs}ms` : '—'}
                </div>
              </div>
              <div className="metric">
                <div className="metric-label">ABORTED</div>
                <div className="metric-val">{telemetry?.abortedTurns ?? 0}</div>
              </div>
              <div className="metric">
                <div className="metric-label">JOBS</div>
                <div className="metric-val">
                  {telemetry?.activeJobCount ?? 0}/{telemetry?.completedJobCount ?? 0}
                </div>
              </div>
            </div>
          </section>

          <section className="panel">
            <div className="panel-header">
              <h2 className="panel-title">Fast Gate · sarvam-prism</h2>
              {telemetry?.lastGate && (
                <span className="pill pill-gold">{telemetry.lastGate.decision}</span>
              )}
            </div>
            {telemetry?.lastGate ? (
              <>
                <p style={{ margin: 0, fontSize: '0.78rem', color: 'var(--muted)' }}>
                  {telemetry.lastGate.reason} ({telemetry.lastGate.latencyMs}ms ·{' '}
                  {telemetry.lastGate.model})
                </p>
                <div className="prob-list">
                  {(['CONTINUE_LISTENING', 'QUICK_REPLY', 'DELEGATE_DEEP_WORK'] as const).map(
                    (key) => {
                      const pct = Math.round(telemetry.lastGate!.probabilities[key] * 100);
                      return (
                        <div key={key} className="prob-row">
                          <span>{key}</span>
                          <div className="prob-track">
                            <div className="prob-fill" style={{ width: `${pct}%` }} />
                          </div>
                          <span style={{ textAlign: 'right' }}>{pct}%</span>
                        </div>
                      );
                    },
                  )}
                </div>
              </>
            ) : (
              <p style={{ margin: 0, fontSize: '0.8rem', color: 'var(--muted)' }}>
                Waiting for first final utterance.
              </p>
            )}
          </section>

          <section className="panel">
            <div className="panel-header">
              <h2 className="panel-title">Async Deep-Work Jobs · sarvam-105b</h2>
              <span className="brand-sub">{jobs.length} total</span>
            </div>
            {jobs.length === 0 ? (
              <p style={{ margin: 0, fontSize: '0.8rem', color: 'var(--muted)' }}>
                No background jobs yet. Try a planning or comparison prompt to spawn one without
                blocking the voice loop.
              </p>
            ) : (
              jobs.map((job) => (
                <div key={job.jobId} className="job-card">
                  <div className="job-top">
                    <span>{job.jobId}</span>
                    <span className={JOB_STATUS_CLASS[job.status]}>
                      <span className="dot" />
                      {job.status}
                      {job.durationMs !== undefined ? ` · ${job.durationMs}ms` : ''}
                    </span>
                  </div>
                  <p className="job-prompt">{job.prompt}</p>
                  {job.result && (
                    <>
                      <p className="job-summary">{job.result.summary}</p>
                      {job.result.plan && job.result.plan.length > 0 && (
                        <ul className="job-plan">
                          {job.result.plan.map((line) => (
                            <li key={line}>{line}</li>
                          ))}
                        </ul>
                      )}
                      {job.result.toolCalls.length > 0 && (
                        <div className="job-tools">
                          {job.result.toolCalls.map((call, idx) => (
                            <span key={`${call.tool}-${idx}`}>
                              tool: <strong>{call.tool}</strong> ({call.durationMs}ms)
                            </span>
                          ))}
                        </div>
                      )}
                    </>
                  )}
                  {job.error && (
                    <p style={{ margin: '6px 0 0', fontSize: '0.78rem', color: 'var(--red)' }}>
                      {job.error}
                    </p>
                  )}
                </div>
              ))
            )}
          </section>

          <section className="panel">
            <div className="panel-header">
              <h2 className="panel-title">WebSocket Event Stream</h2>
              <span className="brand-sub">{eventLog.length} recent</span>
            </div>
            <div className="event-log">
              {eventLog.map((item) => (
                <div key={item.id} className="log-row">
                  <span style={{ color: 'var(--muted)' }}>{item.timestamp}</span>
                  <span className={item.direction === 'in' ? 'log-in' : 'log-out'}>
                    {item.direction === 'in' ? 'IN' : 'OUT'}
                  </span>
                  <span>{item.type}</span>
                  <span className="log-detail">{item.detail}</span>
                </div>
              ))}
            </div>
          </section>
        </aside>
      </div>
    </div>
  );
}
