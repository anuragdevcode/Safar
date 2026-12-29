import { useEffect, useRef, useState } from 'react';
import {
  CheckCircle2,
  Film,
  Loader2,
  Mic,
  ShieldCheck,
  Square,
  Trash2,
  Upload,
  Volume2,
} from 'lucide-react';
import { SUPPORTED_LANGUAGES, type LanguageCode } from '../constants/languages';
import {
  startClipRecorder,
  type ActiveClipRecorder,
  type RecordedClip,
} from '../services/audioRecorder';
import {
  DUB_RATE_INR_PER_MIN,
  calculateDubCostInr,
  createStudioVoice,
  deleteStudioVoice,
  listStudioVoices,
  narrateWithStudioVoice,
  pollDubJob,
  startDubJob,
  type DubStatusResult,
  type StudioVoice,
} from '../services/sarvamProducts';
import { SkeletonBlock } from './Skeleton';

interface TravelStoryStudioProps {
  sessionId?: string;
  language: LanguageCode;
  journalSummaryText: string;
}

const MAX_NARRATION_CHARS = 1000;

const CONSENT_PHRASE =
  'I agree to let Safar clone my own voice for my personal travel recaps.';

/**
 * Sarvam Content Studio inside JournalDocument:
 * (a) Consented Voice Cloning (`POST /api/content-studio/voices` + narrate across 10 languages + delete)
 * (b) Cost-guarded short-clip Dubber (explicit ₹40/min cost preview, confirm checkbox, live poll, SRT preview)
 */
export function TravelStoryStudio({
  sessionId,
  language,
  journalSummaryText,
}: TravelStoryStudioProps) {
  const [tab, setTab] = useState<'clone' | 'dub'>('clone');

  // Cloning state
  const [voices, setVoices] = useState<StudioVoice[]>([]);
  const [maxVoices, setMaxVoices] = useState(50);
  const [loadingVoices, setLoadingVoices] = useState(false);
  const [voiceName, setVoiceName] = useState('My travel voice');
  const [narrationLang, setNarrationLang] = useState<LanguageCode>(language);
  const [refClip, setRefClip] = useState<RecordedClip | null>(null);
  const [consentClip, setConsentClip] = useState<RecordedClip | null>(null);
  const [recordingSlot, setRecordingSlot] = useState<'ref' | 'consent' | null>(null);
  const [recSeconds, setRecSeconds] = useState(0);
  const [creatingVoice, setCreatingVoice] = useState(false);
  const [lastPermitHash, setLastPermitHash] = useState<string | null>(null);
  const [cloneError, setCloneError] = useState<string | null>(null);
  const [selectedVoiceId, setSelectedVoiceId] = useState<string>('');
  const [narrating, setNarrating] = useState(false);
  const [narrationAudioUrl, setNarrationAudioUrl] = useState<string | null>(null);

  // Dubbing state
  const dubFileRef = useRef<HTMLInputElement | null>(null);
  const [dubFile, setDubFile] = useState<File | null>(null);
  const [sourceLang, setSourceLang] = useState<LanguageCode>('en-IN');
  const [targetLang, setTargetLang] = useState<LanguageCode>(language === 'en-IN' ? 'hi-IN' : language);
  const [durationSec, setDurationSec] = useState(15);
  const [confirmCost, setConfirmCost] = useState(false);
  const [startingDub, setStartingDub] = useState(false);
  const [dubJobId, setDubJobId] = useState<string | null>(null);
  const [dubStatus, setDubStatus] = useState<DubStatusResult | null>(null);
  const [dubError, setDubError] = useState<string | null>(null);

  const recorderRef = useRef<ActiveClipRecorder | null>(null);
  const recTimerRef = useRef<number | null>(null);
  const pollTimerRef = useRef<number | null>(null);
  const activeDubJobRef = useRef<string | null>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      activeDubJobRef.current = null;
    };
  }, []);

  useEffect(() => {
    setNarrationLang(language);
    if (language !== 'en-IN') setTargetLang(language);
  }, [language]);

  useEffect(() => {
    return () => {
      if (recTimerRef.current) window.clearInterval(recTimerRef.current);
      if (pollTimerRef.current) window.clearInterval(pollTimerRef.current);
      recorderRef.current?.cancel();
    };
  }, []);

  useEffect(() => {
    return () => {
      if (narrationAudioUrl) URL.revokeObjectURL(narrationAudioUrl);
    };
  }, [narrationAudioUrl]);

  const refreshVoices = async () => {
    setLoadingVoices(true);
    const res = await listStudioVoices();
    setLoadingVoices(false);
    if (res.ok) {
      setVoices(res.data.voices ?? []);
      setMaxVoices(res.data.max_voices ?? 50);
      if (!selectedVoiceId && res.data.voices?.length) {
        setSelectedVoiceId(res.data.voices[0].voice_id);
      }
    }
  };

  useEffect(() => {
    void refreshVoices();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const stopRecordingSlot = async () => {
    const slot = recordingSlot;
    const rec = recorderRef.current;
    if (!slot || !rec) return;
    recorderRef.current = null;
    if (recTimerRef.current) window.clearInterval(recTimerRef.current);
    recTimerRef.current = null;
    setRecordingSlot(null);
    try {
      const clip = await rec.stop();
      if (slot === 'ref') setRefClip(clip);
      else setConsentClip(clip);
    } catch (err) {
      setCloneError(err instanceof Error ? err.message : 'Recording failed.');
    }
  };

  const startRecordingSlot = async (slot: 'ref' | 'consent') => {
    setCloneError(null);
    setRecSeconds(0);
    try {
      const rec = await startClipRecorder();
      recorderRef.current = rec;
      setRecordingSlot(slot);
      recTimerRef.current = window.setInterval(() => setRecSeconds((s) => s + 1), 1000);
    } catch {
      setCloneError('Microphone permission denied or unavailable.');
    }
  };

  const handleCreateVoice = async () => {
    if (!refClip || !consentClip || !voiceName.trim()) return;
    setCreatingVoice(true);
    setCloneError(null);
    const res = await createStudioVoice(
      refClip.blob,
      consentClip.blob,
      voiceName.trim(),
      narrationLang,
      { refFilename: refClip.filename, consentFilename: consentClip.filename },
    );
    setCreatingVoice(false);
    if (!res.ok) {
      setCloneError(res.error);
      return;
    }
    setLastPermitHash(res.data.permit_hash ?? null);
    setSelectedVoiceId(res.data.voice_id);
    setRefClip(null);
    setConsentClip(null);
    await refreshVoices();
  };

  const handleDeleteVoice = async (voiceId: string) => {
    setCloneError(null);
    const res = await deleteStudioVoice(voiceId);
    if (!res.ok) {
      setCloneError(res.error);
      return;
    }
    if (selectedVoiceId === voiceId) setSelectedVoiceId('');
    await refreshVoices();
  };

  const narrationText = journalSummaryText.slice(0, MAX_NARRATION_CHARS);
  const isNarrationTruncated = journalSummaryText.length > MAX_NARRATION_CHARS;

  const handleNarrate = async () => {
    if (!selectedVoiceId) return;
    setNarrating(true);
    setCloneError(null);
    const res = await narrateWithStudioVoice({
      voice_id: selectedVoiceId,
      text: narrationText,
      language: narrationLang,
      session_id: sessionId,
    });
    setNarrating(false);
    if (!res.ok) {
      setCloneError(res.error);
      return;
    }
    if (narrationAudioUrl) URL.revokeObjectURL(narrationAudioUrl);
    let byteChars: string;
    try {
      const cleanB64 = res.data.audio_b64.replace(/^data:[^,]+,/, '').replace(/\s+/g, '');
      byteChars = atob(cleanB64);
    } catch {
      setCloneError('Could not decode narrated audio response.');
      return;
    }
    const byteNums = new Uint8Array(byteChars.length);
    for (let i = 0; i < byteChars.length; i += 1) {
      byteNums[i] = byteChars.charCodeAt(i);
    }
    if (!mountedRef.current) return;
    const blob = new Blob([byteNums], { type: res.data.content_type || 'audio/wav' });
    setNarrationAudioUrl(URL.createObjectURL(blob));
  };

  const estimatedDubCost = calculateDubCostInr(durationSec);

  const handleStartDub = async () => {
    if (!dubFile || !confirmCost) return;
    setStartingDub(true);
    setDubError(null);
    setDubStatus(null);
    const res = await startDubJob(dubFile, {
      sourceLanguage: sourceLang,
      targetLanguage: targetLang,
      durationSeconds: durationSec,
      confirmCost,
    });
    if (!mountedRef.current) return;
    setStartingDub(false);
    if (!res.ok) {
      setDubError(res.error);
      return;
    }
    const jobId = res.data.job_id;
    activeDubJobRef.current = jobId;
    setDubJobId(jobId);
    if (pollTimerRef.current) window.clearInterval(pollTimerRef.current);
    let consecutiveErrors = 0;
    const stopPolling = () => {
      if (pollTimerRef.current) {
        window.clearInterval(pollTimerRef.current);
        pollTimerRef.current = null;
      }
    };
    const pollOnce = async () => {
      if (!mountedRef.current || activeDubJobRef.current !== jobId) {
        stopPolling();
        return;
      }
      const st = await pollDubJob(jobId);
      if (!mountedRef.current || activeDubJobRef.current !== jobId) return;
      if (st.ok) {
        consecutiveErrors = 0;
        setDubStatus(st.data);
        if (['completed', 'done', 'failed', 'error'].includes(st.data.status.toLowerCase())) {
          stopPolling();
        }
        return;
      }
      consecutiveErrors += 1;
      if (consecutiveErrors >= 3) {
        stopPolling();
        setDubError(st.error || 'Could not check dubbing job status. Please retry.');
      }
    };
    void pollOnce();
    pollTimerRef.current = window.setInterval(() => void pollOnce(), 4000);
  };

  const srtPreview = (() => {
    if (!dubStatus?.exports) return '';
    if (!Array.isArray(dubStatus.exports)) {
      return dubStatus.exports.srt || dubStatus.exports.subtitle_text || '';
    }
    const hit = dubStatus.exports.find((a) => typeof a.srt === 'string' || typeof a.content === 'string');
    return (hit?.srt || hit?.content || '') as string;
  })();

  return (
    <section
      aria-label="Travel Story Studio"
      className="no-print space-y-4 rounded-[var(--radius-xl)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] p-5 sm:p-6"
    >
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[var(--color-border)] pb-3">
        <div>
          <p className="font-eyebrow text-[var(--color-muted)]">
            Content Studio · Voices &amp; Dubbing
          </p>
          <h3 className="font-editorial mt-0.5 text-[1.95rem] leading-none text-[var(--color-ink)]">
            Travel Story Studio
          </h3>
        </div>

        <div className="inline-flex rounded-[var(--radius-full)] border border-[var(--color-border)] bg-[var(--color-surface)] p-1">
          <button
            type="button"
            onClick={() => setTab('clone')}
            className={`inline-flex h-7 items-center gap-1.5 rounded-[var(--radius-full)] px-3 text-[0.75rem] font-medium transition-colors ${
              tab === 'clone'
                ? 'bg-[var(--color-ink)] text-[var(--color-paper-raised)]'
                : 'text-[var(--color-ink-secondary)] hover:text-[var(--color-ink)]'
            }`}
          >
            <Mic className="h-3.5 w-3.5" aria-hidden="true" />
            My Voice
          </button>
          <button
            type="button"
            onClick={() => setTab('dub')}
            className={`inline-flex h-7 items-center gap-1.5 rounded-[var(--radius-full)] px-3 text-[0.75rem] font-medium transition-colors ${
              tab === 'dub'
                ? 'bg-[var(--color-ink)] text-[var(--color-paper-raised)]'
                : 'text-[var(--color-ink-secondary)] hover:text-[var(--color-ink)]'
            }`}
          >
            <Film className="h-3.5 w-3.5" aria-hidden="true" />
            Clip Dubber
          </button>
        </div>
      </div>

      {tab === 'clone' ? (
        <div className="space-y-4">
          <div className="rounded-[var(--radius-md)] border border-[var(--color-forest)]/30 bg-[var(--color-forest-soft)]/70 px-3.5 py-2.5 text-[0.78rem] text-[var(--color-forest-text)]">
            <span className="inline-flex items-center gap-1.5 font-medium">
              <ShieldCheck className="h-4 w-4 shrink-0" aria-hidden="true" />
              Consent-verified voice cloning
            </span>
            <p className="mt-1 opacity-90">
              Saaras transcribes your consent phrase and Sarvam Prism verifies intent before issuing a hash-bound permit for your personal <code className="font-meta">svc-</code> voice.
            </p>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1 text-[0.78rem]">
              <span className="font-eyebrow text-[0.58rem] text-[var(--color-muted)]">Voice label</span>
              <input
                type="text"
                value={voiceName}
                onChange={(e) => setVoiceName(e.target.value)}
                maxLength={60}
                className="h-9 w-full rounded-[var(--radius-sm)] border border-[var(--color-border-strong)] bg-[var(--color-canvas)] px-3 text-[0.85rem]"
              />
            </label>
            <label className="space-y-1 text-[0.78rem]">
              <span className="font-eyebrow text-[0.58rem] text-[var(--color-muted)]">Narration language</span>
              <select
                value={narrationLang}
                onChange={(e) => setNarrationLang(e.target.value as LanguageCode)}
                className="h-9 w-full rounded-[var(--radius-sm)] border border-[var(--color-border-strong)] bg-[var(--color-canvas)] px-2.5 text-[0.85rem]"
              >
                {SUPPORTED_LANGUAGES.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.nativeName} · {l.name}
                  </option>
                ))}
              </select>
            </label>
          </div>

          {/* 2-step Recorder */}
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-canvas)] p-3.5 space-y-2">
              <p className="font-eyebrow text-[0.58rem] text-[var(--color-muted)]">
                Step 1 · 10–15s Voice Sample
              </p>
              <p className="text-[0.76rem] text-[var(--color-ink-secondary)]">
                Speak naturally about a trip you loved for 10–15 seconds.
              </p>
              <div className="flex items-center justify-between gap-2 pt-1">
                {recordingSlot === 'ref' ? (
                  <button
                    type="button"
                    onClick={() => void stopRecordingSlot()}
                    className="inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-full)] bg-[var(--color-danger)] px-3 text-[0.75rem] font-medium text-white"
                  >
                    <Square className="h-3 w-3 fill-current" />
                    Stop ({recSeconds}s)
                  </button>
                ) : (
                  <button
                    type="button"
                    disabled={recordingSlot !== null}
                    onClick={() => void startRecordingSlot('ref')}
                    className="inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] px-3 text-[0.75rem] font-medium hover:border-[var(--color-ink)] disabled:opacity-45"
                  >
                    <Mic className="h-3.5 w-3.5" />
                    {refClip ? 'Re-record sample' : 'Record sample'}
                  </button>
                )}
                {refClip && (
                  <span className="font-meta text-[0.7rem] text-[var(--color-forest-text)]">
                    {refClip.durationSec}s ready
                  </span>
                )}
              </div>
            </div>

            <div className="rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-canvas)] p-3.5 space-y-2">
              <p className="font-eyebrow text-[0.58rem] text-[var(--color-muted)]">
                Step 2 · Spoken Consent Phrase
              </p>
              <p className="text-[0.76rem] italic text-[var(--color-ink)]">
                “{CONSENT_PHRASE}”
              </p>
              <div className="flex items-center justify-between gap-2 pt-1">
                {recordingSlot === 'consent' ? (
                  <button
                    type="button"
                    onClick={() => void stopRecordingSlot()}
                    className="inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-full)] bg-[var(--color-danger)] px-3 text-[0.75rem] font-medium text-white"
                  >
                    <Square className="h-3 w-3 fill-current" />
                    Stop ({recSeconds}s)
                  </button>
                ) : (
                  <button
                    type="button"
                    disabled={recordingSlot !== null}
                    onClick={() => void startRecordingSlot('consent')}
                    className="inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] px-3 text-[0.75rem] font-medium hover:border-[var(--color-ink)] disabled:opacity-45"
                  >
                    <Mic className="h-3.5 w-3.5" />
                    {consentClip ? 'Re-record consent' : 'Record consent'}
                  </button>
                )}
                {consentClip && (
                  <span className="font-meta text-[0.7rem] text-[var(--color-forest-text)]">
                    {consentClip.durationSec}s ready
                  </span>
                )}
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-meta text-[0.7rem] text-[var(--color-muted)]">
              Saved voices: {voices.length}/{maxVoices}
              {lastPermitHash ? ` · permit ${lastPermitHash.slice(0, 10)}…` : ''}
            </span>
            <button
              type="button"
              disabled={!refClip || !consentClip || !voiceName.trim() || creatingVoice}
              onClick={() => void handleCreateVoice()}
              className="inline-flex h-9 items-center gap-1.5 rounded-[var(--radius-full)] bg-[var(--color-ink)] px-4 text-[0.8rem] font-medium text-[var(--color-paper-raised)] hover:bg-[var(--color-accent)] hover:text-[var(--color-ink)] disabled:opacity-45"
            >
              {creatingVoice && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {creatingVoice ? 'Verifying & saving…' : 'Verify consent & save voice'}
            </button>
          </div>

          {/* Saved voices list & narrate */}
          <div className="space-y-2 border-t border-[var(--color-border)] pt-3">
            {loadingVoices ? (
              <div role="status" aria-busy="true" aria-live="polite" className="flex flex-wrap items-center gap-2">
                <span className="sr-only">Loading saved voices…</span>
                <SkeletonBlock className="h-7 w-28 rounded-[var(--radius-full)]" variant="sun" />
                <SkeletonBlock className="h-7 w-24 rounded-[var(--radius-full)]" />
                <SkeletonBlock className="h-7 w-32 rounded-[var(--radius-full)]" />
              </div>
            ) : voices.length === 0 ? (
              <p className="text-[0.78rem] text-[var(--color-muted)]">
                No personal voices saved yet. Record a sample and consent phrase above to narrate this journal in your own voice.
              </p>
            ) : (
              <div className="flex flex-wrap items-center gap-2">
                {voices.map((v) => {
                  const active = selectedVoiceId === v.voice_id;
                  return (
                    <div
                      key={v.voice_id}
                      className={`inline-flex items-center gap-1.5 rounded-[var(--radius-full)] border px-2.5 py-1 text-[0.76rem] ${
                        active
                          ? 'border-[var(--color-ink)] bg-[var(--color-accent-soft)] font-medium'
                          : 'border-[var(--color-border-strong)] bg-[var(--color-canvas)]'
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => setSelectedVoiceId(v.voice_id)}
                        className="inline-flex items-center gap-1"
                      >
                        {active && <CheckCircle2 className="h-3.5 w-3.5 text-[var(--color-forest-text)]" />}
                        <span>{v.name || v.voice_id.slice(0, 12)}</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleDeleteVoice(v.voice_id)}
                        aria-label={`Delete voice ${v.name || v.voice_id}`}
                        className="ml-0.5 text-[var(--color-muted)] hover:text-[var(--color-danger-text)]"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    </div>
                  );
                })}

                <div className="ml-auto flex flex-wrap items-center gap-2">
                  <span
                    className={`font-meta text-[0.68rem] ${
                      isNarrationTruncated
                        ? 'text-[var(--color-warning)]'
                        : 'text-[var(--color-muted)]'
                    }`}
                  >
                    {narrationText.length}/{MAX_NARRATION_CHARS} chars
                    {isNarrationTruncated ? ' (truncated)' : ''}
                  </span>
                  <button
                    type="button"
                    disabled={!selectedVoiceId || narrating}
                    onClick={() => void handleNarrate()}
                    className="inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-full)] bg-[var(--color-forest)] px-3.5 text-[0.76rem] font-medium text-[var(--color-forest-ink)] hover:opacity-90 disabled:opacity-45"
                  >
                    {narrating ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Volume2 className="h-3.5 w-3.5" />}
                    Narrate journal
                  </button>
                </div>
              </div>
            )}

            {narrationAudioUrl && (
              <div className="pt-2">
                <audio controls src={narrationAudioUrl} className="w-full h-9" />
              </div>
            )}
          </div>

          {cloneError && (
            <p
              role="status"
              className="rounded-[var(--radius-md)] border border-[var(--color-border-strong)] bg-[var(--color-warning-soft)] px-3 py-2 text-[0.76rem] text-[var(--color-warning)]"
            >
              {cloneError}
            </p>
          )}
        </div>
      ) : (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-[var(--radius-md)] border border-[var(--color-border-strong)] bg-[var(--color-warning-soft)] px-3.5 py-2.5 text-[0.78rem] text-[var(--color-warning)]">
            <span>
              Cost-guarded dubbing: <strong>₹{DUB_RATE_INR_PER_MIN}/min</strong> per target language (capped at 30s clips).
            </span>
            <span className="font-meta font-semibold">
              Est. ₹{estimatedDubCost.toFixed(2)}
            </span>
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            <label className="space-y-1 text-[0.78rem]">
              <span className="font-eyebrow text-[0.58rem] text-[var(--color-muted)]">Source lang</span>
              <select
                value={sourceLang}
                onChange={(e) => setSourceLang(e.target.value as LanguageCode)}
                className="h-9 w-full rounded-[var(--radius-sm)] border border-[var(--color-border-strong)] bg-[var(--color-canvas)] px-2 text-[0.82rem]"
              >
                {SUPPORTED_LANGUAGES.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.nativeName} · {l.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1 text-[0.78rem]">
              <span className="font-eyebrow text-[0.58rem] text-[var(--color-muted)]">Target lang</span>
              <select
                value={targetLang}
                onChange={(e) => setTargetLang(e.target.value as LanguageCode)}
                className="h-9 w-full rounded-[var(--radius-sm)] border border-[var(--color-border-strong)] bg-[var(--color-canvas)] px-2 text-[0.82rem]"
              >
                {SUPPORTED_LANGUAGES.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.nativeName} · {l.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1 text-[0.78rem]">
              <span className="font-eyebrow text-[0.58rem] text-[var(--color-muted)]">
                Clip length (max 30s)
              </span>
              <input
                type="number"
                min={5}
                max={30}
                value={durationSec}
                onChange={(e) => {
                  setDurationSec(Math.max(5, Math.min(30, Number(e.target.value) || 15)));
                  setConfirmCost(false);
                }}
                className="h-9 w-full rounded-[var(--radius-sm)] border border-[var(--color-border-strong)] bg-[var(--color-canvas)] px-3 font-meta text-[0.85rem]"
              />
            </label>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <input
              ref={dubFileRef}
              type="file"
              accept="video/mp4,video/webm,audio/wav,audio/mpeg,audio/mp4"
              className="hidden"
              onChange={(e) => {
                setDubFile(e.target.files?.[0] ?? null);
                e.target.value = '';
              }}
            />
            <button
              type="button"
              onClick={() => dubFileRef.current?.click()}
              className="inline-flex h-9 items-center gap-1.5 rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-canvas)] px-4 text-[0.8rem] font-medium hover:border-[var(--color-ink)]"
            >
              <Upload className="h-3.5 w-3.5" />
              {dubFile ? dubFile.name : 'Choose short clip (<=30s)'}
            </button>

            <label className="inline-flex cursor-pointer items-center gap-2 text-[0.78rem] text-[var(--color-ink-secondary)]">
              <input
                type="checkbox"
                checked={confirmCost}
                onChange={(e) => setConfirmCost(e.target.checked)}
                className="h-4 w-4 accent-[var(--color-forest)]"
              />
              I approve est. ₹{estimatedDubCost.toFixed(2)} dubbing cost
            </label>

            <button
              type="button"
              disabled={!dubFile || !confirmCost || startingDub}
              onClick={() => void handleStartDub()}
              className="ml-auto inline-flex h-9 items-center gap-1.5 rounded-[var(--radius-full)] bg-[var(--color-ink)] px-4 text-[0.8rem] font-medium text-[var(--color-paper-raised)] hover:bg-[var(--color-accent)] hover:text-[var(--color-ink)] disabled:opacity-45"
            >
              {startingDub && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              Start dub
            </button>
          </div>

          {dubError && (
            <p
              role="status"
              className="rounded-[var(--radius-md)] border border-[var(--color-danger)]/35 bg-[var(--color-danger-soft)] px-3 py-2 text-[0.76rem] text-[var(--color-danger-text)]"
            >
              {dubError}
            </p>
          )}

          {dubJobId && (
            <div className="space-y-2 rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-canvas)] p-3.5">
              <div className="flex items-center justify-between font-meta text-[0.72rem]">
                <span>Job {dubJobId.slice(0, 12)}</span>
                <span className="font-semibold text-[var(--color-ink)]">
                  {dubStatus?.status || 'queued'}
                </span>
              </div>
              {srtPreview && (
                <div>
                  <p className="font-eyebrow mb-1 text-[0.58rem] text-[var(--color-muted)]">
                    SRT Subtitle Preview
                  </p>
                  <pre className="max-h-[160px] overflow-auto rounded-[var(--radius-sm)] bg-[var(--color-surface)] p-2.5 font-meta text-[0.68rem] whitespace-pre-wrap text-[var(--color-ink-secondary)] safar-scroll">
                    {srtPreview}
                  </pre>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
