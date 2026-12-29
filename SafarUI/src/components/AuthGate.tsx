import { useCallback, useEffect, useRef, useState } from 'react';
import { AnimatePresence, MotionConfig, motion } from 'motion/react';
import App from '../App';
import { getStrings } from '../constants/i18n';
import { fetchAuthStatus, logoutSession, type AuthStatus, type AuthUser } from '../services/auth';
import { clearSarvamTrace, fetchSarvamHealth, type SarvamHealthPayload } from '../services/sarvamProducts';
import { resetEventDispatcherState } from '../services/eventDispatcher';
import { resetRealtimeTransport } from '../services/intentRouter';
import { useSafarStore } from '../store/useSafarStore';
import { LoginPage } from './LoginPage';
import { SafarLogo } from './SafarLogo';
import { SarvamProductStrip, SarvamStackDrawer } from './SarvamStackDrawer';

/**
 * Checks session status once on load while immediately showing Safar's New Year
 * resolution pitch and 11-Sarvam-product strip (even during Render free-tier wake-up).
 * Guests enter via one-click POST /api/auth/guest; invite/admin login stays optional.
 */
export function AuthGate() {
  const [status, setStatus] = useState<AuthStatus | null>(null);
  const [health, setHealth] = useState<SarvamHealthPayload | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [slowWake, setSlowWake] = useState(false);

  const preferredLanguage = useSafarStore((s) => s.preferences.profile.preferredLanguage);
  const updateProfile = useSafarStore((s) => s.updateProfile);
  const t = getStrings(preferredLanguage);
  const errorReachServerRef = useRef(t.errorReachServer);
  errorReachServerRef.current = t.errorReachServer;

  const checkSession = useCallback(async () => {
    setError(null);
    setSlowWake(false);
    // Health is informational; never let it delay rendering the app shell.
    void fetchSarvamHealth().then((hRes) => {
      if (hRes.ok) setHealth(hRes.data);
    });
    try {
      const data = await fetchAuthStatus();
      setStatus(data);
    } catch (err) {
      setError(
        err instanceof Error && err.message.includes('wake up')
          ? err.message
          : errorReachServerRef.current,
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

  const clearClientSession = useCallback(() => {
    resetRealtimeTransport();
    resetEventDispatcherState();
    clearSarvamTrace();
    useSafarStore.getState().resetUserState();
  }, []);

  const handleLogout = useCallback(async () => {
    clearClientSession();
    await logoutSession();
    setStatus((prev) =>
      prev
        ? { ...prev, authenticated: !prev.authRequired, user: null }
        : prev,
    );
  }, [clearClientSession]);

  useEffect(() => {
    const onUnauthorized = () => {
      clearClientSession();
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
  }, [clearClientSession, handleLogout]);

  const handleLoginSuccess = useCallback((user: AuthUser) => {
    setStatus((prev) =>
      prev
        ? { ...prev, authenticated: true, user }
        : {
            authenticated: true,
            authRequired: true,
            signupEnabled: false,
            demoGuestEnabled: true,
            ownerName: user.name,
            contactHint: '',
            user,
          },
    );
    if (!health) {
      void fetchSarvamHealth().then((r) => {
        if (r.ok) setHealth(r.data);
      });
    }
  }, [health]);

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
            className="safar-sunwash flex min-h-[100dvh] w-full flex-col items-center justify-center gap-5 px-6 text-center text-[var(--color-ink)]"
          >
            <SafarLogo size="md" />
            <div className="max-w-[460px] space-y-2">
              <p className="font-editorial text-[2rem] leading-tight text-[var(--color-ink)]">
                {t.welcomeTitle}
              </p>
              <p className="text-[0.9rem] leading-relaxed text-[var(--color-ink-secondary)]">
                {t.resolutionPitch}
              </p>
            </div>

            <div className="w-full max-w-[520px] rounded-[var(--radius-xl)] border border-[var(--color-border-strong)]/80 bg-[var(--color-paper-raised)]/75 p-4 backdrop-blur-sm">
              <SarvamProductStrip health={health} compact />
            </div>

            {error ? (
              <div className="flex flex-col items-center gap-2 text-center">
                <p className="text-[0.875rem] text-[var(--color-ink-secondary)]">{error}</p>
                <button
                  type="button"
                  onClick={() => void checkSession()}
                  className="rounded-[var(--radius-full)] border border-[var(--color-ink)] px-4 py-1.5 text-[0.8125rem] font-medium hover:bg-[var(--color-ink)] hover:text-[var(--color-paper-raised)]"
                >
                  {t.retry}
                </button>
              </div>
            ) : (
              <div className="flex flex-col items-center gap-1.5 text-center">
                <p className="font-eyebrow text-[var(--color-muted)]">
                  {slowWake ? t.wakingServer : t.checkingAccess}
                </p>
                {slowWake && (
                  <motion.p
                    initial={{ opacity: 0, y: 4 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.3, ease: [0.22, 1, 0.36, 1] }}
                    className="max-w-[38ch] text-[0.8125rem] leading-relaxed text-[var(--color-ink-secondary)]"
                  >
                    {t.coldStartNote}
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
            demoGuestEnabled={status.demoGuestEnabled ?? true}
            health={health}
            language={preferredLanguage}
            onChangeLanguage={(lang) => updateProfile({ preferredLanguage: lang })}
            onInspectStack={() => setDrawerOpen(true)}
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
            <App
              initialHealth={health}
              isGuestUser={Boolean(status.user?.isGuest || status.user?.role === 'guest')}
            />
          </motion.div>
        )}
      </AnimatePresence>

      <SarvamStackDrawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        health={health}
        onRefreshHealth={setHealth}
      />
    </MotionConfig>
  );
}
