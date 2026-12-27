import { useEffect, useRef, useState } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import {
  ArrowUp,
  FileUp,
  ImagePlus,
  Link2,
  MessageSquare,
  Plus,
  Sparkles,
  Square,
  Volume2,
  VolumeX,
} from 'lucide-react';
import type { LanguageCode } from '../constants/languages';
import { getStrings } from '../constants/i18n';
import { VoiceControls, type Controls } from './VoiceControls';
import { VoiceCompanion } from './VoiceCompanion';
import { DictateButton } from './DictateButton';
import { ThinkingDots } from './Skeleton';
import type { CompanionState } from '../types/trip';

interface CompanionDockProps {
  companionState: CompanionState;
  amplitude: number;
  targetPoint: { x: number; y: number } | null;
  liveTranscript: string;
  latestReply: string;
  inputValue: string;
  ttsEnabled: boolean;
  isResearching: boolean;
  quickPrompts: string[];
  showQuickPrompts?: boolean;
  centered?: boolean;
  language: LanguageCode;
  sessionId: string;
  onInputChange: (val: string) => void;
  onSubmitText: (text: string) => void;
  voice: Controls | null;
  onToggleMic: () => void;
  onInterrupt: () => void;
  onToggleTts: () => void;
  onUploadInspiration: (file: File) => void;
  onOpenDocumentImport: () => void;
  onOpenCoworkBrief: () => void;
  onSubmitLink?: (url: string) => void;
  onOpenTranscript: () => void;
}

const ACTIVE_VOICE_LABELS: Partial<Record<CompanionState, string>> = {
  listening: 'Listening…',
  understanding: 'Understanding your request…',
  researching: 'Researching options…',
  speaking: 'Speaking reply…',
  awaiting_confirmation: 'Waiting for your confirmation',
};

/**
 * ChatGPT-inspired compact non-occluding Voice & Chat Composer:
 * - Lives in real flex layout flow below the scroll area (never overlaps cards or maps).
 * - Matte solid warm-ivory surface beneath a subtle fade seam so text never bleeds behind blur.
 * - Unchanged glossy frosted-glass `VoiceCompanion` compass is the single voice/interrupt control.
 * - Auto-growing textarea (max ~4 lines) + progressive-disclosure `+` menu for photo, link, TTS & history.
 * - Shows a live caption ONLY while actively listening, speaking, understanding, or researching.
 */
export function CompanionDock({
  companionState,
  amplitude,
  targetPoint,
  liveTranscript,
  latestReply,
  inputValue,
  ttsEnabled,
  isResearching,
  quickPrompts,
  showQuickPrompts = false,
  centered = false,
  language,
  sessionId,
  onInputChange,
  onSubmitText,
  voice,
  onToggleMic,
  onInterrupt,
  onToggleTts,
  onUploadInspiration,
  onOpenDocumentImport,
  onOpenCoworkBrief,
  onSubmitLink,
  onOpenTranscript,
}: CompanionDockProps) {
  const t = getStrings(language);
  const fileRef = useRef<HTMLInputElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const [focused, setFocused] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [linkMode, setLinkMode] = useState(false);

  const activeVoiceLabels: Partial<Record<CompanionState, string>> = {
    listening: t.listening,
    understanding: t.understanding,
    researching: t.researching,
    speaking: t.speaking,
    awaiting_confirmation: 'Waiting for your confirmation',
  };

  // Auto-grow textarea cleanly up to 4 lines (~120px)
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 120)}px`;
  }, [inputValue]);

  // Close `+` menu on outside click / Escape
  useEffect(() => {
    if (!menuOpen) return;
    const onDocClick = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMenuOpen(false);
    };
    document.addEventListener('mousedown', onDocClick);
    window.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDocClick);
      window.removeEventListener('keydown', onKey);
    };
  }, [menuOpen]);

  const submitCurrent = () => {
    const trimmed = inputValue.trim();
    if (!trimmed) return;
    if ((linkMode || /^https?:\/\//i.test(trimmed)) && onSubmitLink) {
      onSubmitLink(trimmed);
      setLinkMode(false);
    } else {
      onSubmitText(trimmed);
    }
    onInputChange('');
  };

  const activeLiveBanner =
    liveTranscript
      ? `“${liveTranscript}”`
      : companionState !== 'idle' && companionState !== 'interrupted' && companionState !== 'error_recovery'
        ? activeVoiceLabels[companionState] ?? ACTIVE_VOICE_LABELS[companionState] ?? ''
        : '';

  const visiblePrompts =
    showQuickPrompts &&
    quickPrompts.length > 0 &&
    !focused &&
    !inputValue.trim() &&
    companionState === 'idle';

  return (
    <div className="no-print relative z-[var(--z-dock)] min-w-0 max-w-full shrink-0 bg-[var(--color-canvas)]">
      {/* Subtle seamless top fade mask where scrolling cards melt gently into the composer zone */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-x-0 -top-8 h-8"
        style={{
          background:
            'linear-gradient(to bottom, rgba(250, 247, 240, 0) 0%, var(--color-canvas) 100%)',
        }}
      />

      <div
        className={`min-w-0 max-w-full px-4 pt-2 pb-[max(0.75rem,env(safe-area-inset-bottom))] sm:px-6 ${
          centered ? 'mx-auto w-full max-w-[720px]' : 'w-full lg:px-7'
        }`}
      >
        {voice && <div className="mb-2"><VoiceControls voice={voice} sessionId={sessionId} /></div>}
        {/* Live voice/researching status pill (only rendered when active — never duplicates idle reply) */}
        <AnimatePresence initial={false}>
          {activeLiveBanner && (!voice || liveTranscript) && (
            <motion.div
              key={activeLiveBanner.slice(0, 28)}
              role="status"
              aria-live="polite"
              initial={{ opacity: 0, y: 4 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: 2 }}
              transition={{ duration: 0.18 }}
              className="mb-2 flex items-center justify-between gap-2 rounded-[var(--radius-full)] border border-[var(--color-border)] bg-[var(--color-surface)] px-3.5 py-1.5 text-[0.78rem]"
            >
              <span
                className={`inline-flex min-w-0 items-center gap-2 ${
                  liveTranscript
                    ? 'font-medium text-[var(--color-ink)]'
                    : 'text-[var(--color-ink-secondary)]'
                }`}
              >
                {!liveTranscript && (isResearching || companionState === 'understanding') && (
                  <ThinkingDots className="shrink-0" />
                )}
                <span className="truncate">{activeLiveBanner}</span>
              </span>
              {isResearching && (
                <button
                  type="button"
                  onClick={onInterrupt}
                  className="shrink-0 font-eyebrow text-[0.6rem] text-[var(--color-ink)] underline underline-offset-2"
                >
                  Stop
                </button>
              )}
            </motion.div>
          )}
        </AnimatePresence>

        {latestReply && (
          <button type="button" onClick={onOpenTranscript} className="mb-2 line-clamp-2 text-left text-sm text-[var(--color-ink-secondary)]">
            {latestReply}
          </button>
        )}
        {/* Contextual quick prompts — strictly on Explore when idle */}
        <AnimatePresence initial={false}>
          {visiblePrompts && (
            <motion.div
              initial={{ opacity: 0, y: 4 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.16 }}
              className="mb-2 flex min-w-0 max-w-full items-center gap-1.5 overflow-x-auto pb-0.5 safar-scroll"
            >
              {quickPrompts.slice(0, 3).map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  onClick={() => onSubmitText(prompt)}
                  className="shrink-0 rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] px-3 py-1 text-[0.75rem] font-medium text-[var(--color-ink-secondary)] transition-colors hover:border-[var(--color-ink)] hover:text-[var(--color-ink)]"
                >
                  {prompt}
                </button>
              ))}
            </motion.div>
          )}
        </AnimatePresence>

        {/* Compact Single-Row Matte Composer Pill (~60px idle) */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            submitCurrent();
          }}
          className="relative flex min-w-0 max-w-full items-end gap-2 rounded-[28px] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] px-2 py-1.5 shadow-[var(--shadow-subtle)] transition-shadow focus-within:border-[var(--color-ink)] focus-within:shadow-[0_6px_22px_rgba(25,24,20,0.07)]"
        >
          {/* Single unmistakable Voice / Interrupt trigger — UNCHANGED glossy frosted-glass compass */}
          <motion.div layoutId="safar-voice-companion" className="shrink-0 pb-0.5">
            <VoiceCompanion
              state={companionState}
              size="compact"
              amplitude={amplitude}
              targetPoint={targetPoint}
              ariaLabel={voice?.label ?? 'Start voice mode'}
              onClick={onToggleMic}
            />
          </motion.div>

          {/* Auto-growing multiline textarea (Enter sends, Shift+Enter newline) */}
          <textarea
            ref={textareaRef}
            rows={1}
            value={inputValue}
            onFocus={() => setFocused(true)}
            onBlur={() => setFocused(false)}
            onChange={(e) => onInputChange(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                submitCurrent();
              }
            }}
            placeholder={
              linkMode
                ? t.linkPlaceholder
                : companionState === 'listening'
                  ? t.listening
                  : t.askPlaceholder
            }
            aria-label="Message Safar"
            className="max-h-[120px] min-h-[40px] flex-1 resize-none bg-transparent py-2.5 text-[0.9375rem] leading-[1.4] text-[var(--color-ink)] placeholder:text-[var(--color-muted)] focus:outline-none safar-scroll"
          />

          <input
            ref={fileRef}
            type="file"
            accept="image/jpeg,image/png,image/webp"
            className="hidden"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) onUploadInspiration(file);
              e.target.value = '';
            }}
          />

          <div className="shrink-0 pb-1">
            <DictateButton
              language={language}
              sessionId={sessionId}
              compact
              label={t.dictate}
              onResult={(text) =>
                onInputChange(inputValue ? `${inputValue.trim()} ${text}` : text)
              }
            />
          </div>

          {/* Progressive-disclosure `+` menu (photo, doc AI, link, cowork brief, TTS toggle, history) */}
          <div ref={menuRef} className="relative shrink-0 pb-1">
            <button
              type="button"
              onClick={() => setMenuOpen((v) => !v)}
              aria-expanded={menuOpen}
              aria-haspopup="menu"
              aria-label={t.moreOptions}
              title={t.moreOptions}
              className={`inline-flex h-9 w-9 items-center justify-center rounded-full transition-colors ${
                menuOpen || linkMode
                  ? 'bg-[var(--color-surface)] text-[var(--color-ink)]'
                  : 'text-[var(--color-ink-secondary)] hover:bg-[var(--color-surface)] hover:text-[var(--color-ink)]'
              }`}
            >
              <Plus
                className={`h-4 w-4 transition-transform ${menuOpen ? 'rotate-45' : ''}`}
                aria-hidden="true"
              />
            </button>

            <AnimatePresence>
              {menuOpen && (
                <motion.div
                  role="menu"
                  initial={{ opacity: 0, y: 6, scale: 0.97 }}
                  animate={{ opacity: 1, y: 0, scale: 1 }}
                  exit={{ opacity: 0, y: 4, scale: 0.97 }}
                  transition={{ duration: 0.14 }}
                  className="absolute bottom-[calc(100%+8px)] right-0 z-50 w-[238px] rounded-[var(--radius-lg)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] p-1.5 shadow-[var(--shadow-float)]"
                >
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setMenuOpen(false);
                      onOpenDocumentImport();
                    }}
                    className="flex w-full items-center gap-2.5 rounded-[var(--radius-sm)] px-3 py-2 text-left text-[0.8125rem] text-[var(--color-ink)] hover:bg-[var(--color-surface)]"
                  >
                    <FileUp className="h-4 w-4 text-[var(--color-ink-secondary)]" aria-hidden="true" />
                    {t.importTicket}
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setMenuOpen(false);
                      fileRef.current?.click();
                    }}
                    className="flex w-full items-center gap-2.5 rounded-[var(--radius-sm)] px-3 py-2 text-left text-[0.8125rem] text-[var(--color-ink)] hover:bg-[var(--color-surface)]"
                  >
                    <ImagePlus className="h-4 w-4 text-[var(--color-ink-secondary)]" aria-hidden="true" />
                    <span>{t.uploadPhoto}</span>
                  </button>
                  <p className="px-3 pb-1.5 text-[0.65rem] text-[var(--color-muted)]">
                    {t.heicHint}
                  </p>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setLinkMode((v) => !v);
                      setMenuOpen(false);
                      textareaRef.current?.focus();
                    }}
                    className="flex w-full items-center gap-2.5 rounded-[var(--radius-sm)] px-3 py-2 text-left text-[0.8125rem] text-[var(--color-ink)] hover:bg-[var(--color-surface)]"
                  >
                    <Link2 className="h-4 w-4 text-[var(--color-ink-secondary)]" aria-hidden="true" />
                    {linkMode ? t.cancelLinkMode : t.pasteLink}
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setMenuOpen(false);
                      onOpenCoworkBrief();
                    }}
                    className="flex w-full items-center gap-2.5 rounded-[var(--radius-sm)] px-3 py-2 text-left text-[0.8125rem] text-[var(--color-ink)] hover:bg-[var(--color-surface)]"
                  >
                    <Sparkles className="h-4 w-4 text-[var(--color-accent-text)]" aria-hidden="true" />
                    {t.coworkBrief}
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      onToggleTts();
                      setMenuOpen(false);
                    }}
                    className="flex w-full items-center justify-between gap-2 rounded-[var(--radius-sm)] px-3 py-2 text-left text-[0.8125rem] text-[var(--color-ink)] hover:bg-[var(--color-surface)]"
                  >
                    <span className="inline-flex items-center gap-2.5">
                      {ttsEnabled ? (
                        <Volume2 className="h-4 w-4 text-[var(--color-forest-text)]" aria-hidden="true" />
                      ) : (
                        <VolumeX className="h-4 w-4 text-[var(--color-ink-secondary)]" aria-hidden="true" />
                      )}
                      {t.readAloud}
                    </span>
                    <span className="font-eyebrow text-[0.58rem] text-[var(--color-muted)]">
                      {ttsEnabled ? 'On' : 'Off'}
                    </span>
                  </button>
                  <div className="my-1 border-t border-[var(--color-border)]" />
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setMenuOpen(false);
                      onOpenTranscript();
                    }}
                    className="flex w-full items-center gap-2.5 rounded-[var(--radius-sm)] px-3 py-2 text-left text-[0.8125rem] text-[var(--color-ink)] hover:bg-[var(--color-surface)]"
                  >
                    <MessageSquare className="h-4 w-4 text-[var(--color-ink-secondary)]" aria-hidden="true" />
                    {t.history}
                  </button>
                </motion.div>
              )}
            </AnimatePresence>
          </div>

          {/* Primary Send / Stop button in the exact same right-hand slot */}
          <div className="shrink-0 pb-1">
            {isResearching && !inputValue.trim() ? (
              <button
                type="button"
                onClick={onInterrupt}
                aria-label="Stop research"
                className="inline-flex h-9 w-9 items-center justify-center rounded-full bg-[var(--color-ink)] text-[var(--color-accent)] transition-colors hover:opacity-90"
              >
                <Square className="h-3.5 w-3.5 fill-current" aria-hidden="true" />
              </button>
            ) : (
              <button
                type="submit"
                disabled={!inputValue.trim()}
                aria-label="Send message"
                className="inline-flex h-9 w-9 items-center justify-center rounded-full bg-[var(--color-ink)] text-[var(--color-paper-raised)] transition-colors hover:bg-[var(--color-accent)] hover:text-[var(--color-ink)] disabled:bg-[var(--color-surface)] disabled:text-[var(--color-muted)] disabled:opacity-70"
              >
                <ArrowUp className="h-4 w-4" aria-hidden="true" />
              </button>
            )}
          </div>
        </form>
      </div>
    </div>
  );
}
