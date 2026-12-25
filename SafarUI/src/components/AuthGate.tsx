import { useCallback, useEffect, useState } from 'react';
import { AnimatePresence, MotionConfig, motion } from 'motion/react';
import App from '../App';
import { fetchAuthStatus, logoutSession, type AuthStatus, type AuthUser } from '../services/auth';
import { disposeRealtimeTransport } from '../services/intentRouter';
import { LoginPage } from './LoginPage';
import { SafarLogo } from './SafarLogo';

/**
 * Checks session status once on load, renders LoginPage when unauthenticated,
 * and transitions smoothly into App once signed in (preventing unauthenticated API traffic).
 */
export function AuthGate() {
  const [status, setStatus] = useState<AuthStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [slowWake, setSlowWake] = useState(false);

  const checkSession = useCallback(async () => {
    try {
      setError(null);
      setSlowWake(false);
      const data = await fetchAuthStatus();
      setStatus(data);
    } catch (err) {
      setError(
        err instanceof Error && err.message.includes('wake up')
          ? err.message
          : 'Cannot reach Safar server. Please retry.',
      );
    }
  }, []);

  useEffect(() => {
    void checkSession();
  }, [checkSession]);

  useEffect(() => {
    if (status || error) {
      setSlowWake(false);
      return;
    }
    const timer = window.setTimeout(() => setSlowWake(true), 2500);
    return () => window.clearTimeout(timer);
  }, [status, error]);

  const handleLogout = useCallback(async () => {
    disposeRealtimeTransport();
    await logoutSession();
    setStatus((prev) =>
      prev
        ? { ...prev, authenticated: !prev.authRequired, user: null }
        : prev,
    );
  }, []);

  useEffect(() => {
    const onUnauthorized = () => {
      disposeRealtimeTransport();
      setStatus((prev) =>
        prev && prev.authRequired
          ? { ...prev, authenticated: false, user: null }
          : prev,
      );
    };
    const onLogout = () => {
      void handleLogout();
    };
    window.addEventListener('safar:unauthorized', onUnauthorized);
    window.addEventListener('safar:logout', onLogout);
    return () => {
      window.removeEventListener('safar:unauthorized', onUnauthorized);
      window.removeEventListener('safar:logout', onLogout);
    };
  }, [handleLogout]);

  const handleLoginSuccess = useCallback((user: AuthUser) => {
    setStatus((prev) =>
      prev
        ? { ...prev, authenticated: true, user }
        : {
            authenticated: true,
            authRequired: true,
            signupEnabled: false,
            ownerName: user.name,
            contactHint: '',
            user,
          },
    );
  }, []);

  return (
    <MotionConfig reducedMotion="user">
      <AnimatePresence mode="wait">
        {!status ? (
          <motion.div
            key="auth-loading"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.24 }}
            className="safar-sunwash flex min-h-[100dvh] w-full flex-col items-center justify-center gap-4 px-6 text-[var(--color-ink)]"
          >
            <SafarLogo size="md" />
            {error ? (
              <div className="flex flex-col items-center gap-2 text-center">
                <p className="text-[0.875rem] text-[var(--color-ink-secondary)]">{error}</p>
                <button
                  type="button"
                  onClick={() => void checkSession()}
                  className="rounded-[var(--radius-full)] border border-[var(--color-ink)] px-4 py-1.5 text-[0.8125rem] font-medium hover:bg-[var(--color-ink)] hover:text-[var(--color-paper-raised)]"
                >
                  Retry
                </button>
              </div>
            ) : (
              <div className="flex flex-col items-center gap-1.5 text-center">
                <p className="font-eyebrow text-[var(--color-muted)]">
                  {slowWake ? 'Waking up Safar’s server…' : 'Checking access…'}
                </p>
                {slowWake && (
                  <motion.p
                    initial={{ opacity: 0, y: 4 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.3, ease: [0.22, 1, 0.36, 1] }}
                    className="max-w-[34ch] text-[0.8125rem] leading-relaxed text-[var(--color-ink-secondary)]"
                  >
                    Free tier takes ~20–30s on first visit — hang tight, your workspace is almost ready.
                  </motion.p>
                )}
              </div>
            )}
          </motion.div>
        ) : status.authRequired && !status.authenticated ? (
          <LoginPage
            key="auth-login"
            ownerName={status.ownerName}
            contactHint={status.contactHint}
            onSuccess={handleLoginSuccess}
          />
        ) : (
          <motion.div
            key="auth-app"
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.36, ease: [0.22, 1, 0.36, 1] }}
            className="min-h-[100dvh]"
          >
            <App />
          </motion.div>
        )}
      </AnimatePresence>
    </MotionConfig>
  );
}
