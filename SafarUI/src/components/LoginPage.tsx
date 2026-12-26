import { useState } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import {
  ArrowRight,
  ChevronDown,
  Eye,
  EyeOff,
  Globe,
  Loader2,
  Lock,
  Mail,
  Sparkles,
} from 'lucide-react';
import { SUPPORTED_LANGUAGES, type LanguageCode } from '../constants/languages';
import { getStrings } from '../constants/i18n';
import { loginAsGuest, loginWithPassword, type AuthUser } from '../services/auth';
import type { SarvamHealthPayload } from '../services/sarvamProducts';
import { SafarLogo } from './SafarLogo';
import { SarvamProductStrip } from './SarvamStackDrawer';

interface LoginPageProps {
  ownerName: string;
  contactHint: string;
  demoGuestEnabled?: boolean;
  health: SarvamHealthPayload | null;
  language: LanguageCode;
  onChangeLanguage: (lang: LanguageCode) => void;
  onInspectStack: () => void;
  onSuccess: (user: AuthUser) => void;
}

/**
 * Zero-login judge-first entry screen sharing Safar's warm-ivory sunwash canvas,
 * hairline compass rings, dashed arc, frosted glass surface, and Bodoni Moda wordmark.
 * Primary CTA opens an isolated guest demo sandbox via POST /api/auth/guest;
 * optional invite/admin sign-in is tucked neatly in a collapsible disclosure.
 */
export function LoginPage({
  demoGuestEnabled = true,
  health,
  language,
  onChangeLanguage,
  onInspectStack,
  onSuccess,
}: LoginPageProps) {
  const t = getStrings(language);
  const [guestLoading, setGuestLoading] = useState(false);
  const [guestError, setGuestError] = useState<string | null>(null);
  const [showInviteForm, setShowInviteForm] = useState(!demoGuestEnabled);

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleGuestDemo = async () => {
    setGuestLoading(true);
    setGuestError(null);
    try {
      const result = await loginAsGuest();
      if (result.ok) {
        onSuccess(result.user);
      } else {
        setGuestError(result.error);
      }
    } catch {
      setGuestError(t.errorReachServer);
    } finally {
      setGuestLoading(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!email.trim() || !password) {
      setError('Enter both your email and password.');
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const result = await loginWithPassword(email, password);
      if (result.ok) {
        onSuccess(result.user);
      } else {
        setError(result.error);
      }
    } catch {
      setError(t.errorReachServer);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <motion.section
      key="safar-login-page"
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -18, scale: 0.985 }}
      transition={{ duration: 0.42, ease: [0.22, 1, 0.36, 1] }}
      className="safar-sunwash relative flex min-h-[100dvh] w-full flex-col items-center justify-center overflow-hidden px-5 py-10 text-[var(--color-ink)]"
    >
      {/* Matching hairline compass rings & dashed editorial arc from ArrivalCanvas */}
      <svg
        viewBox="0 0 1120 680"
        preserveAspectRatio="xMidYMid slice"
        className="pointer-events-none absolute inset-0 h-full w-full opacity-55"
        aria-hidden="true"
      >
        <g fill="none" stroke="var(--color-ink)" strokeOpacity="0.14" strokeWidth="1">
          <circle cx="560" cy="340" r="196" />
          <circle cx="560" cy="340" r="286" strokeDasharray="2 7" />
          <circle cx="560" cy="340" r="392" strokeOpacity="0.09" />
          <line x1="560" y1="126" x2="560" y2="144" />
          <line x1="560" y1="536" x2="560" y2="554" />
          <line x1="346" y1="340" x2="364" y2="340" />
          <line x1="756" y1="340" x2="774" y2="340" />
        </g>
        <path
          d="M110 560 C290 540, 390 420, 560 340 S860 155, 1020 130"
          fill="none"
          stroke="var(--color-ink)"
          strokeOpacity="0.14"
          strokeWidth="1.25"
          strokeDasharray="4 7"
        />
        <circle cx="110" cy="560" r="4.5" fill="var(--color-ink)" fillOpacity="0.28" />
        <circle
          cx="1020"
          cy="130"
          r="5"
          fill="var(--color-canvas)"
          stroke="var(--color-ink)"
          strokeOpacity="0.32"
          strokeWidth="1.5"
        />
      </svg>

      {/* Compact language picker pinned cleanly top-right */}
      <div className="absolute right-4 top-4 z-20">
        <label className="safar-glass inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-full)] px-3 text-[0.75rem] font-medium text-[var(--color-ink)]">
          <Globe className="h-3.5 w-3.5 text-[var(--color-ink-secondary)]" aria-hidden="true" />
          <select
            value={language}
            onChange={(e) => onChangeLanguage(e.target.value as LanguageCode)}
            aria-label="Interface language"
            className="bg-transparent pr-0.5 text-[0.75rem] font-medium text-[var(--color-ink)] focus:outline-none"
          >
            {SUPPORTED_LANGUAGES.map((lang) => (
              <option key={lang.code} value={lang.code}>
                {lang.nativeName} · {lang.name}
              </option>
            ))}
          </select>
        </label>
      </div>

      <div className="relative z-10 flex w-full max-w-[540px] flex-col items-center">
        <motion.div
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.36, delay: 0.04, ease: [0.22, 1, 0.36, 1] }}
          className="mb-3 flex flex-col items-center gap-1.5 text-center"
        >
          <SafarLogo size="sm" />
          <span className="font-eyebrow text-[var(--color-ink-secondary)]">
            {t.aiTravelAgent}
          </span>
        </motion.div>

        <motion.h1
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.4, delay: 0.08, ease: [0.22, 1, 0.36, 1] }}
          className="font-editorial mb-2.5 text-center leading-[0.98] text-[var(--color-ink)]"
          style={{ fontSize: 'clamp(2.55rem, 5.4vw, 3.85rem)' }}
        >
          {t.welcomeTitle}
        </motion.h1>

        <motion.p
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.38, delay: 0.12, ease: [0.22, 1, 0.36, 1] }}
          className="mb-6 max-w-[46ch] text-center text-[0.95rem] leading-relaxed text-[var(--color-ink-secondary)]"
        >
          {t.resolutionPitch}
        </motion.p>

        {/* Primary zero-login judge sandbox card */}
        <motion.div
          initial={{ opacity: 0, y: 14, scale: 0.985 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          transition={{ duration: 0.42, delay: 0.16, ease: [0.22, 1, 0.36, 1] }}
          className="safar-glass-strong w-full space-y-5 rounded-[var(--radius-xl)] p-5 shadow-[var(--shadow-float)] sm:p-7"
        >
          {demoGuestEnabled && (
            <div className="space-y-2.5">
              <button
                type="button"
                disabled={guestLoading}
                onClick={() => void handleGuestDemo()}
                className="group inline-flex h-12 w-full items-center justify-center gap-2.5 rounded-[var(--radius-full)] bg-[var(--color-ink)] px-6 text-[0.975rem] font-semibold text-[var(--color-paper-raised)] shadow-[var(--shadow-subtle)] transition-colors hover:bg-[var(--color-accent)] hover:text-[var(--color-accent-ink)] disabled:opacity-65"
              >
                {guestLoading ? (
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                ) : (
                  <Sparkles className="h-4 w-4" aria-hidden="true" />
                )}
                <span>{guestLoading ? t.startingDemo : t.tryLiveDemo}</span>
                {!guestLoading && (
                  <ArrowRight
                    className="h-4 w-4 transition-transform group-hover:translate-x-0.5"
                    aria-hidden="true"
                  />
                )}
              </button>

              <p className="text-center text-[0.76rem] text-[var(--color-ink-secondary)]">
                {t.demoSubnote}
              </p>

              {guestError && (
                <p
                  role="alert"
                  className="rounded-[var(--radius-sm)] border border-[var(--color-danger)]/30 bg-[var(--color-danger-soft)] px-3 py-2 text-center text-[0.8125rem] text-[var(--color-danger-text)]"
                >
                  {guestError}
                </p>
              )}
            </div>
          )}

          {/* Compact 11-Sarvam-product strip visible immediately */}
          <div className={demoGuestEnabled ? 'border-t border-[var(--color-border)] pt-4' : ''}>
            <SarvamProductStrip health={health} compact onInspect={onInspectStack} />
          </div>

          {/* Secondary collapsible invite/admin sign-in */}
          <div className="border-t border-[var(--color-border)] pt-3">
            <button
              type="button"
              onClick={() => setShowInviteForm((v) => !v)}
              aria-expanded={showInviteForm}
              className="flex w-full items-center justify-center gap-1.5 py-1 text-[0.78rem] font-medium text-[var(--color-ink-secondary)] transition-colors hover:text-[var(--color-ink)]"
            >
              <span>{t.inviteToggle}</span>
              <ChevronDown
                className={`h-3.5 w-3.5 transition-transform ${showInviteForm ? 'rotate-180' : ''}`}
                aria-hidden="true"
              />
            </button>

            <AnimatePresence initial={false}>
              {showInviteForm && (
                <motion.form
                  onSubmit={handleSubmit}
                  initial={{ opacity: 0, height: 0 }}
                  animate={{ opacity: 1, height: 'auto' }}
                  exit={{ opacity: 0, height: 0 }}
                  transition={{ duration: 0.2 }}
                  className="overflow-hidden"
                >
                  <div className="space-y-3 pt-3">
                    <div className="space-y-1">
                      <label
                        htmlFor="safar-login-email"
                        className="font-eyebrow block text-[0.62rem] text-[var(--color-ink-secondary)]"
                      >
                        {t.emailLabel}
                      </label>
                      <div className="relative flex items-center">
                        <Mail
                          className="pointer-events-none absolute left-3.5 h-4 w-4 text-[var(--color-muted)]"
                          aria-hidden="true"
                        />
                        <input
                          id="safar-login-email"
                          type="email"
                          autoComplete="username"
                          required
                          value={email}
                          onChange={(e) => {
                            setEmail(e.target.value);
                            if (error) setError(null);
                          }}
                          placeholder="you@safar.com"
                          className="h-10 w-full rounded-[var(--radius-md)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] pl-10 pr-3.5 text-[0.9rem] text-[var(--color-ink)] placeholder:text-[var(--color-muted)] focus:border-[var(--color-ink)] focus:outline-none"
                        />
                      </div>
                    </div>

                    <div className="space-y-1">
                      <label
                        htmlFor="safar-login-password"
                        className="font-eyebrow block text-[0.62rem] text-[var(--color-ink-secondary)]"
                      >
                        {t.passwordLabel}
                      </label>
                      <div className="relative flex items-center">
                        <Lock
                          className="pointer-events-none absolute left-3.5 h-4 w-4 text-[var(--color-muted)]"
                          aria-hidden="true"
                        />
                        <input
                          id="safar-login-password"
                          type={showPassword ? 'text' : 'password'}
                          autoComplete="current-password"
                          required
                          value={password}
                          onChange={(e) => {
                            setPassword(e.target.value);
                            if (error) setError(null);
                          }}
                          placeholder="Enter your password"
                          className="h-10 w-full rounded-[var(--radius-md)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] pl-10 pr-11 text-[0.9rem] text-[var(--color-ink)] placeholder:text-[var(--color-muted)] focus:border-[var(--color-ink)] focus:outline-none"
                        />
                        <button
                          type="button"
                          onClick={() => setShowPassword((v) => !v)}
                          aria-label={showPassword ? 'Hide password' : 'Show password'}
                          className="absolute right-2 inline-flex h-8 w-8 items-center justify-center rounded-full text-[var(--color-muted)] hover:bg-[var(--color-surface)] hover:text-[var(--color-ink)]"
                        >
                          {showPassword ? (
                            <EyeOff className="h-4 w-4" aria-hidden="true" />
                          ) : (
                            <Eye className="h-4 w-4" aria-hidden="true" />
                          )}
                        </button>
                      </div>
                    </div>

                    {error && (
                      <p
                        role="alert"
                        className="rounded-[var(--radius-sm)] border border-[var(--color-danger)]/30 bg-[var(--color-danger-soft)] px-3 py-2 text-[0.8rem] text-[var(--color-danger-text)]"
                      >
                        {error}
                      </p>
                    )}

                    <button
                      type="submit"
                      disabled={submitting}
                      className="inline-flex h-10 w-full items-center justify-center gap-2 rounded-[var(--radius-full)] border border-[var(--color-ink)] bg-[var(--color-paper-raised)] px-5 text-[0.875rem] font-medium text-[var(--color-ink)] transition-colors hover:bg-[var(--color-ink)] hover:text-[var(--color-paper-raised)] disabled:opacity-60"
                    >
                      <span>{submitting ? t.signingIn : t.signInBtn}</span>
                    </button>

                    <p className="text-center text-[0.72rem] text-[var(--color-muted)]">
                      {t.inviteFooter}
                    </p>
                  </div>
                </motion.form>
              )}
            </AnimatePresence>
          </div>
        </motion.div>
      </div>
    </motion.section>
  );
}
