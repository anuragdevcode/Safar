import { useState } from 'react';
import { motion } from 'motion/react';
import { ArrowRight, Eye, EyeOff, Lock, Mail, MessageCircle } from 'lucide-react';
import { loginWithPassword, type AuthUser } from '../services/auth';
import { SafarLogo } from './SafarLogo';

interface LoginPageProps {
  ownerName: string;
  contactHint: string;
  onSuccess: (user: AuthUser) => void;
}

/**
 * Private invite-only login screen sharing Safar's exact warm-ivory sunwash canvas,
 * hairline compass rings, dashed arc, frosted glass surface, and serif wordmark
 * so logging in flows seamlessly into the ArrivalCanvas.
 */
export function LoginPage({ contactHint, onSuccess }: LoginPageProps) {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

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
      setError('Unable to reach Safar. Please try again in a moment.');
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
      className="safar-sunwash relative flex min-h-[100dvh] w-full flex-col items-center justify-center overflow-hidden px-5 py-12 text-[var(--color-ink)]"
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

      <div className="relative z-10 flex w-full max-w-[440px] flex-col items-center">
        {/* Shared brand wordmark & eyebrow */}
        <motion.div
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.36, delay: 0.05, ease: [0.22, 1, 0.36, 1] }}
          className="mb-3 flex flex-col items-center gap-1.5 text-center"
        >
          <SafarLogo size="sm" />
          <span className="font-eyebrow text-[var(--color-ink-secondary)]">
            Private Hackathon Preview
          </span>
        </motion.div>

        <motion.h1
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.4, delay: 0.1, ease: [0.22, 1, 0.36, 1] }}
          className="font-editorial mb-2 text-center leading-[0.98] text-[var(--color-ink)]"
          style={{ fontSize: 'clamp(2.5rem, 5vw, 3.6rem)' }}
        >
          Welcome aboard.
        </motion.h1>

        <motion.p
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.38, delay: 0.14, ease: [0.22, 1, 0.36, 1] }}
          className="mb-7 max-w-[38ch] text-center text-[0.9375rem] text-[var(--color-ink-secondary)]"
        >
          Sign in with your invited credentials to unlock Safar’s live voice & travel workspace.
        </motion.p>

        {/* Frosted glass login card matching ArrivalCanvas dock styling */}
        <motion.form
          onSubmit={handleSubmit}
          initial={{ opacity: 0, y: 14, scale: 0.985 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          transition={{ duration: 0.44, delay: 0.18, ease: [0.22, 1, 0.36, 1] }}
          className="safar-glass-strong w-full space-y-4 rounded-[var(--radius-xl)] p-6 shadow-[var(--shadow-float)] sm:p-7"
        >
          <div className="space-y-1.5">
            <label
              htmlFor="safar-login-email"
              className="font-eyebrow block text-[0.65rem] text-[var(--color-ink-secondary)]"
            >
              Email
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
                autoFocus
                required
                value={email}
                onChange={(e) => {
                  setEmail(e.target.value);
                  if (error) setError(null);
                }}
                placeholder="you@safar.com"
                className="h-11 w-full rounded-[var(--radius-md)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] pl-10 pr-3.5 text-[0.9375rem] text-[var(--color-ink)] placeholder:text-[var(--color-muted)] transition-colors focus:border-[var(--color-ink)] focus:outline-none"
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="safar-login-password"
              className="font-eyebrow block text-[0.65rem] text-[var(--color-ink-secondary)]"
            >
              Password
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
                className="h-11 w-full rounded-[var(--radius-md)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] pl-10 pr-11 text-[0.9375rem] text-[var(--color-ink)] placeholder:text-[var(--color-muted)] transition-colors focus:border-[var(--color-ink)] focus:outline-none"
              />
              <button
                type="button"
                onClick={() => setShowPassword((v) => !v)}
                aria-label={showPassword ? 'Hide password' : 'Show password'}
                className="absolute right-2 inline-flex h-8 w-8 items-center justify-center rounded-full text-[var(--color-muted)] transition-colors hover:bg-[var(--color-surface)] hover:text-[var(--color-ink)]"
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
            <motion.p
              role="alert"
              initial={{ opacity: 0, y: -4 }}
              animate={{ opacity: 1, y: 0 }}
              className="rounded-[var(--radius-sm)] border border-[var(--color-danger)]/30 bg-[var(--color-danger-soft)] px-3 py-2 text-[0.8125rem] text-[var(--color-danger-text)]"
            >
              {error}
            </motion.p>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="group inline-flex h-11 w-full items-center justify-center gap-2 rounded-[var(--radius-full)] bg-[var(--color-ink)] px-5 text-[0.9375rem] font-medium text-[var(--color-paper-raised)] transition-colors hover:bg-[var(--color-accent)] hover:text-[var(--color-accent-ink)] disabled:opacity-60"
          >
            <span>{submitting ? 'Signing in…' : 'Enter Safar'}</span>
            <ArrowRight
              className="h-4 w-4 transition-transform group-hover:translate-x-0.5"
              aria-hidden="true"
            />
          </button>

          <p className="text-center text-[0.75rem] text-[var(--color-muted)]">
            Invite-only access · Public signup is disabled
          </p>
        </motion.form>

        {/* Warm DM-the-owner note */}
        <motion.div
          initial={{ opacity: 0, y: 6 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.24, delay: 0.14, ease: [0.22, 1, 0.36, 1] }}
          className="safar-glass mt-5 flex items-center gap-2.5 rounded-[var(--radius-full)] px-4 py-2 text-[0.8125rem] text-[var(--color-ink-secondary)]"
        >
          <MessageCircle
            className="h-3.5 w-3.5 shrink-0 text-[var(--color-accent-text)]"
            aria-hidden="true"
          />
          <span>{contactHint}</span>
        </motion.div>
      </div>
    </motion.section>
  );
}
