import { AnimatePresence, motion } from 'motion/react';
import { X, ArrowRight, Bookmark, LogOut, Trash2, Mic, Volume2 } from 'lucide-react';
import { SUPPORTED_LANGUAGES, type LanguageCode } from '../constants/languages';
import { getStrings } from '../constants/i18n';
import { DESTINATIONS } from '../data/destinations';
import type { ConversationTurn, DestinationProfile, TripState, UserProfile } from '../types/trip';
import { formatINR } from '../services/budget';
import { SafeImage } from './PriceSourceBadge';

export type DrawerKind = 'trips' | 'saved' | 'profile' | 'transcript' | null;

interface DrawerSheetProps {
  openDrawer: DrawerKind;
  onClose: () => void;
  savedTrips: TripState[];
  activeTrip: TripState;
  destinationsById?: Record<string, DestinationProfile>;
  savedExperienceIds: string[];
  profile: UserProfile;
  conversation: ConversationTurn[];
  isGuestUser?: boolean;
  onLoadTrip: (trip: TripState) => void;
  onDeleteTrip: (id: string) => void;
  onAddSavedToTrip: (expId: string, destId: string) => void;
  onUpdateProfile: (patch: Partial<UserProfile>) => void;
}

export function DrawerSheet({
  openDrawer,
  onClose,
  savedTrips,
  activeTrip,
  destinationsById = DESTINATIONS,
  savedExperienceIds,
  profile,
  conversation,
  isGuestUser = false,
  onLoadTrip,
  onDeleteTrip,
  onAddSavedToTrip,
  onUpdateProfile,
}: DrawerSheetProps) {
  const t = getStrings(profile.preferredLanguage);
  const allSavedExps = Object.values(destinationsById).flatMap((d) =>
    d.experiences
      .filter((e) => savedExperienceIds.includes(e.id))
      .map((exp) => ({ exp, dest: d }))
  );

  return (
    <AnimatePresence>
      {openDrawer && (
        <>
          <motion.div
            key="drawer-backdrop"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={onClose}
            className="fixed inset-0 z-[var(--z-drawer)] bg-[var(--color-ink)]/22 backdrop-blur-[1px]"
          />

          <motion.aside
            key="drawer-panel"
            role="dialog"
            aria-modal="true"
            aria-label={
              openDrawer === 'trips'
                ? 'My Trips'
                : openDrawer === 'saved'
                  ? 'Saved experiences'
                  : openDrawer === 'profile'
                    ? 'Profile and voice settings'
                    : 'Conversation history'
            }
            initial={{ x: '100%' }}
            animate={{ x: 0 }}
            exit={{ x: '100%' }}
            transition={{ duration: 0.28, ease: [0.22, 1, 0.36, 1] }}
            className="fixed right-0 top-0 bottom-0 z-[var(--z-modal)] flex w-full max-w-[420px] flex-col border-l border-[var(--color-border)] bg-[var(--color-canvas)] shadow-[var(--shadow-sheet)]"
          >
            <div className="flex h-[var(--header-height)] items-center justify-between border-b border-[var(--color-border)] px-5">
              <h2 className="text-[1rem] font-semibold text-[var(--color-ink)]">
                {openDrawer === 'trips'
                  ? 'My Trips'
                  : openDrawer === 'saved'
                    ? 'Saved'
                    : openDrawer === 'profile'
                      ? 'Profile'
                      : 'Conversation'}
              </h2>
              <button
                type="button"
                onClick={onClose}
                aria-label="Close panel"
                className="inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-sm)] text-[var(--color-ink-secondary)] hover:bg-[var(--color-surface)] hover:text-[var(--color-ink)]"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-5 safar-scroll">
              {openDrawer === 'trips' && (
                <div className="space-y-3">
                  {savedTrips.length === 0 ? (
                    <p className="text-[0.875rem] text-[var(--color-ink-secondary)]">
                      Trips you save appear here so you can resume conversation, routes, and packing notes anytime.
                    </p>
                  ) : (
                    savedTrips.map((t) => {
                      const dest = t.destinationProfile ?? (t.destinationId ? destinationsById[t.destinationId] : null);
                      return (
                        <div
                          key={t.id}
                          className="overflow-hidden rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-paper-raised)]"
                        >
                          {dest && (
                            <div className="aspect-[16/7] w-full overflow-hidden bg-[var(--color-surface)]">
                              <SafeImage
                                src={dest.heroImage}
                                alt={dest.name}
                                className="h-full w-full object-cover"
                              />
                            </div>
                          )}
                          <div className="p-4">
                            <div className="flex items-start justify-between gap-2">
                              <div>
                                <p className="text-[0.9375rem] font-semibold text-[var(--color-ink)]">
                                  {t.title}
                                </p>
                                <p className="text-[0.75rem] text-[var(--color-ink-secondary)] mt-0.5">
                                  {t.origin} → {dest?.name ?? 'Open'} · {t.travellers} travellers · {t.month}
                                </p>
                              </div>
                              <span className="font-meta text-[0.75rem] text-[var(--color-ink-secondary)]">
                                {formatINR(t.budgetPerPerson)}
                              </span>
                            </div>

                            <div className="mt-3 flex items-center justify-between border-t border-[var(--color-border)]/70 pt-3">
                              <span className="text-[0.75rem] text-[var(--color-muted)]">{t.updatedAt}</span>
                              <div className="flex items-center gap-2">
                                {t.id !== activeTrip.id && (
                                  <button
                                    type="button"
                                    onClick={() => onDeleteTrip(t.id)}
                                    aria-label={`Delete ${t.title}`}
                                    className="inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-sm)] text-[var(--color-muted)] hover:bg-[var(--color-danger-soft)] hover:text-[var(--color-danger-text)]"
                                  >
                                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                                  </button>
                                )}
                                <button
                                  type="button"
                                  onClick={() => {
                                    onLoadTrip(t);
                                    onClose();
                                  }}
                                  className="inline-flex h-8 items-center gap-1 rounded-[var(--radius-sm)] bg-[var(--color-ink)] px-3 text-[0.8125rem] font-medium text-[var(--color-canvas)] hover:bg-[var(--color-forest)]"
                                >
                                  Resume
                                  <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                                </button>
                              </div>
                            </div>
                          </div>
                        </div>
                      );
                    })
                  )}
                </div>
              )}

              {openDrawer === 'saved' && (
                <div className="space-y-3">
                  {allSavedExps.length === 0 ? (
                    <div className="rounded-[var(--radius-lg)] border border-dashed border-[var(--color-border-strong)] p-6 text-center">
                      <Bookmark className="mx-auto h-5 w-5 text-[var(--color-muted)]" aria-hidden="true" />
                      <p className="mt-2 text-[0.875rem] text-[var(--color-ink-secondary)]">
                        Bookmark any trek, café, or viewpoint while exploring to keep it handy here.
                      </p>
                    </div>
                  ) : (
                    allSavedExps.map(({ exp, dest }) => (
                      <div
                        key={exp.id}
                        className="flex gap-3 rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-paper-raised)] p-3"
                      >
                        <SafeImage
                          src={exp.image}
                          alt={exp.title}
                          className="h-16 w-16 shrink-0 rounded-[var(--radius-sm)] object-cover"
                        />
                        <div className="min-w-0 flex-1">
                          <p className="text-[0.875rem] font-medium text-[var(--color-ink)] truncate">
                            {exp.title}
                          </p>
                          <p className="text-[0.75rem] text-[var(--color-ink-secondary)]">
                            {dest.name} · {exp.costLabel}
                          </p>
                          <button
                            type="button"
                            onClick={() => {
                              onAddSavedToTrip(exp.id, dest.id);
                              onClose();
                            }}
                            className="mt-1.5 text-[0.75rem] font-medium text-[var(--color-forest-text)] underline underline-offset-2"
                          >
                            Integrate into trip
                          </button>
                        </div>
                      </div>
                    ))
                  )}
                </div>
              )}

              {openDrawer === 'profile' && (
                <div className="space-y-5">
                  <div>
                    <label className="block text-[0.75rem] text-[var(--color-ink-secondary)] mb-1">
                      Name
                    </label>
                    <input
                      type="text"
                      value={profile.name} maxLength={100}
                      onChange={(e) => onUpdateProfile({ name: e.target.value })}
                      className="h-9 w-full rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-paper-raised)] px-3 text-[0.875rem]"
                    />
                  </div>
                  <div>
                    <label className="block text-[0.75rem] text-[var(--color-ink-secondary)] mb-1">
                      Home city
                    </label>
                    <input
                      type="text"
                      value={profile.homeCity} maxLength={100}
                      onChange={(e) => onUpdateProfile({ homeCity: e.target.value })}
                      className="h-9 w-full rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-paper-raised)] px-3 text-[0.875rem]"
                    />
                  </div>
                  <div>
                    <label className="block text-[0.75rem] text-[var(--color-ink-secondary)] mb-1">
                      Default dietary note
                    </label>
                    <input
                      type="text"
                      value={profile.dietary} maxLength={100}
                      onChange={(e) => onUpdateProfile({ dietary: e.target.value })}
                      className="h-9 w-full rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-paper-raised)] px-3 text-[0.875rem]"
                    />
                  </div>

                  <div className="space-y-3 border-t border-[var(--color-border)] pt-4">
                    <h3 className="text-[0.875rem] font-semibold text-[var(--color-ink)]">
                      Voice & language
                    </h3>
                    <div className="flex items-center justify-between gap-3">
                      <span className="inline-flex items-center gap-2 text-[0.875rem]">
                        <Mic className="h-4 w-4 text-[var(--color-ink-secondary)]" aria-hidden="true" />
                        Speech recognition locale
                      </span>
                      <select
                        value={profile.preferredLanguage}
                        onChange={(e) =>
                          onUpdateProfile({ preferredLanguage: e.target.value as LanguageCode })
                        }
                        aria-label="Preferred language"
                        className="h-8 rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-paper-raised)] px-2 text-[0.8125rem]"
                      >
                        {SUPPORTED_LANGUAGES.map((lang) => (
                          <option key={lang.code} value={lang.code}>
                            {lang.nativeName} · {lang.name}
                          </option>
                        ))}
                      </select>
                    </div>
                    <label className="flex cursor-pointer items-center justify-between gap-3 text-[0.875rem]">
                      <span className="inline-flex items-center gap-2">
                        <Volume2 className="h-4 w-4 text-[var(--color-ink-secondary)]" aria-hidden="true" />
                        Read text chat replies aloud
                      </span>
                      <input
                        type="checkbox"
                        checked={profile.ttsEnabled}
                        onChange={(e) => onUpdateProfile({ ttsEnabled: e.target.checked })}
                        className="h-4 w-4 accent-[var(--color-forest)]"
                      />
                    </label>
                    <p className="rounded-[var(--radius-md)] bg-[var(--color-surface)] p-3 text-[0.75rem] text-[var(--color-ink-secondary)] leading-relaxed">
                      When Sarvam is configured, your voice and trip request are sent to Sarvam for processing. Otherwise, speech uses your browser’s provider. Fares combine live quotes (when providers are enabled) with clearly labeled estimates.
                    </p>
                    <button
                      type="button"
                      onClick={() => {
                        onClose();
                        window.dispatchEvent(new CustomEvent('safar:logout'));
                      }}
                      className="inline-flex h-9 w-full items-center justify-center gap-2 rounded-[var(--radius-md)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] text-[0.8125rem] font-medium text-[var(--color-danger-text)] transition-colors hover:border-[var(--color-danger)] hover:bg-[var(--color-danger-soft)]"
                    >
                      <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
                      {isGuestUser ? `${t.signOut} (${t.guestBadge})` : t.signOut}
                    </button>
                  </div>
                </div>
              )}

              {openDrawer === 'transcript' && (
                <div className="space-y-4">
                  {conversation.length === 0 ? (
                    <p className="text-[0.875rem] text-[var(--color-ink-secondary)]">
                      Your conversation with Safar appears here as you plan.
                    </p>
                  ) : (
                    conversation.map((turn) => (
                      <div key={turn.id} className="space-y-1">
                        <div className="flex items-center justify-between text-[0.75rem] text-[var(--color-muted)]">
                          <span className="font-medium text-[var(--color-ink)]">
                            {turn.role === 'user' ? 'You' : 'Safar'}
                          </span>
                          <span className="flex items-center gap-2 font-meta">
                            {turn.meta && (
                              <span className="rounded-[var(--radius-sm)] bg-[var(--color-accent-soft)] px-1.5 py-0.5 text-[0.6875rem] text-[var(--color-ink)]">
                                {turn.meta}
                              </span>
                            )}
                            <span>{turn.timestamp}</span>
                          </span>
                        </div>
                        {turn.imagePreview && (
                          <img
                            src={turn.imagePreview}
                            alt="Uploaded travel inspiration"
                            className="h-28 w-44 rounded-[var(--radius-md)] object-cover border border-[var(--color-border)]"
                          />
                        )}
                        <p
                          className={`text-[0.875rem] leading-relaxed ${
                            turn.role === 'user'
                              ? 'text-[var(--color-ink)] font-medium'
                              : 'text-[var(--color-ink-secondary)]'
                          }`}
                        >
                          {turn.text}
                        </p>
                      </div>
                    ))
                  )}
                </div>
              )}
            </div>
          </motion.aside>
        </>
      )}
    </AnimatePresence>
  );
}
