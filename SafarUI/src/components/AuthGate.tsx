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

  const checkSession = useCallback(async () => {
    try {
      setError(null);
      const data = await fetchAuthStatus();
      setStatus(data);
    } catch {
      setError('Cannot reach Safar server. Please retry.');
    }
  }, []);

  useEffect(() => {
    void checkSession();
  }, [checkSession]);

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
              <p className="font-eyebrow text-[var(--color-muted)]">Checking access…</p>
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
