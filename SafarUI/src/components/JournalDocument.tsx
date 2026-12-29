import { useEffect, useMemo, useRef, useState } from 'react';
import { motion } from 'motion/react';
import {
  BookmarkCheck,
  CalendarPlus,
  Check,
  Copy,
  Globe,
  Loader2,
  Printer,
  Plus,
  Square,
  ArrowLeft,
  Volume2,
} from 'lucide-react';
import type {
  BudgetBreakdown,
  DestinationProfile,
  ExperienceItem,
  ItineraryStop,
  Provenance,
  StayOption,
  TransportOption,
  TripState,
} from '../types/trip';
import { SUPPORTED_LANGUAGES, type LanguageCode } from '../constants/languages';
import { formatINR } from '../services/budget';
import { SkeletonBlock } from './Skeleton';
import { downloadCalendarIcs, formatShareSummary } from '../services/export';
import {
  fetchJournalRecapAudio,
  translateJournalPlan,
  type JournalTranslateResponse,
} from '../services/sarvam';
import { SafarLogo } from './SafarLogo';
import { PriceSourceBadge, SafeImage } from './PriceSourceBadge';
import { DictateButton } from './DictateButton';
import { TravelStoryStudio } from './TravelStoryStudio';
import { CoworkBriefPanel } from './CoworkBriefPanel';

interface JournalDocumentProps {
  trip: TripState;
  destination: DestinationProfile;
  experiences?: ExperienceItem[];
  stops: ItineraryStop[];
  transport: TransportOption;
  stay: StayOption;
  budget: BudgetBreakdown;
  pricingProvenance?: Provenance;
  preferredLanguage?: LanguageCode;
  sessionId?: string;
  onTogglePacking: (id: string) => void;
  onAddPackingItem: (label: string) => void;
  onSaveTrip: () => void;
  onBackToEdit: () => void;
  isSavedTrip: boolean;
}

const DESTINATION_CODES: Record<string, string> = {
  rishikesh: 'RSH',
  udaipur: 'UDZ',
  jaipur: 'JAI',
  kasol: 'KSL',
  gokarna: 'GOK',
  landour: 'LDR',
  japan: 'TYO',
};

const DAY_WORDS: Record<number, string> = {
  1: 'One day',
  2: 'Two days',
  3: 'Three days',
  4: 'Four days',
  5: 'Five days',
  6: 'Six days',
  7: 'Seven days',
};

function shortHighlight(stops: ItineraryStop[], day: number): string {
  const dayStops = stops.filter((s) => s.day === day);
  const exp = dayStops.find((s) => s.category !== 'transit' && s.category !== 'stay') ?? dayStops[0];
  if (!exp) return 'Open pace';
  const words = exp.title.split(' ').slice(0, 3).join(' ');
  return words.length > 22 ? `${words.slice(0, 20)}…` : words;
}

/**
 * Keepsake sun-disc + dotted route arc motif from Safar's brand kit.
 */
function RouteSunEmblem() {
  return (
    <svg viewBox="0 0 112 72" className="h-[58px] w-[96px]" fill="none" aria-hidden="true">
      <circle cx="58" cy="36" r="24" fill="var(--color-accent)" />
      <circle cx="58" cy="36" r="29" stroke="var(--color-ink)" strokeOpacity="0.22" strokeWidth="1" />
      <path
        d="M8 58 C26 56, 36 42, 56 34 C72 28, 86 20, 102 18"
        stroke="var(--color-ink)"
        strokeWidth="1.6"
        strokeDasharray="3 4"
        strokeLinecap="round"
      />
      <circle cx="8" cy="58" r="3" fill="var(--color-ink)" />
      <circle cx="102" cy="18" r="3.5" fill="var(--color-paper-raised)" stroke="var(--color-ink)" strokeWidth="1.6" />
    </svg>
  );
}

/**
 * Editorial Travel Journal & Keepsake Trip Kit.
 * Pairs a calm destination photograph with the signature Safar Trip Plan pass
 * (inspired by the Itinerary Kit mockup: serif title, DAY 01 columns, dashed tear-off
 * perforation, and diagonal sun-wash stub with giant serif destination code).
 */
export function JournalDocument({
  trip,
  destination,
  experiences,
  stops,
  transport,
  stay,
  budget,
  pricingProvenance,
  preferredLanguage = 'en-IN',
  sessionId = 'demo-session',
  onTogglePacking,
  onAddPackingItem,
  onSaveTrip,
  onBackToEdit,
  isSavedTrip,
}: JournalDocumentProps) {
  const [newItem, setNewItem] = useState('');
  const [copied, setCopied] = useState(false);

  const [selectedLang, setSelectedLang] = useState<LanguageCode>(preferredLanguage);
  const [showTranslated, setShowTranslated] = useState(false);
  const [translating, setTranslating] = useState(false);
  const [translateError, setTranslateError] = useState<string | null>(null);
  const [translationCache, setTranslationCache] = useState<
    Partial<Record<LanguageCode, JournalTranslateResponse>>
  >({});
  const [translationNotice, setTranslationNotice] = useState<string | null>(null);
  const hadTranslationRef = useRef(false);

  const [recapState, setRecapState] = useState<'idle' | 'loading' | 'playing'>('idle');
  const [recapError, setRecapError] = useState<string | null>(null);
  const [recapScript, setRecapScript] = useState<string>('');
  const [recapMeta, setRecapMeta] = useState<{
    source: string;
    language: string;
    speaker: string;
    offlinePreview?: boolean;
  } | null>(null);

  const translateAbortRef = useRef<AbortController | null>(null);
  const recapAbortRef = useRef<AbortController | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const audioUrlRef = useRef<string | null>(null);

  const expPool = experiences && experiences.length > 0 ? experiences : destination.experiences;
  const selectedExps = expPool.filter((e) =>
    trip.selectedExperienceIds.includes(e.id)
  );
  const countryLabel = destination.country || 'India';
  const countryTag = (destination.countryCode || (countryLabel === 'India' ? 'IN' : countryLabel.slice(0, 2))).toUpperCase();
  const planBadge =
    pricingProvenance?.status === 'live' && !pricingProvenance.isSandbox
      ? 'LIVE QUOTED PLAN'
      : pricingProvenance?.status === 'sandbox'
        ? 'SANDBOX TEST PLAN'
        : pricingProvenance?.status === 'open'
          ? 'OPEN DATA PLAN'
          : 'TRIP PLAN PREVIEW';
  const [calendarDate, setCalendarDate] = useState('');
  const days = Array.from(new Set(stops.map((s) => s.day))).sort((a, b) => a - b);
  const packedCount = trip.packingList.filter((i) => i.checked).length;

  const destCode =
    DESTINATION_CODES[destination.id] ?? destination.name.slice(0, 3).toUpperCase();
  const durationPhrase = DAY_WORDS[trip.days] ?? `${trip.days} days`;
  const daysPadded = String(trip.days).padStart(2, '0');
  const englishPlanTitle = `${durationPhrase} in ${destination.name}.`;

  // Fingerprint content so editing stops or packing list invalidates cached translations.
  const contentFingerprint = useMemo(
    () =>
      JSON.stringify({
        dest: destination.id,
        title: englishPlanTitle,
        stops: stops.map((s) => [s.id, s.title, s.note]),
        packing: trip.packingList.map((p) => [p.id, p.label]),
      }),
    [destination.id, englishPlanTitle, stops, trip.packingList],
  );

  const stopRecap = () => {
    recapAbortRef.current?.abort();
    recapAbortRef.current = null;
    if (audioRef.current) {
      audioRef.current.onended = null;
      audioRef.current.onerror = null;
      audioRef.current.pause();
      audioRef.current = null;
    }
    if (audioUrlRef.current) {
      URL.revokeObjectURL(audioUrlRef.current);
      audioUrlRef.current = null;
    }
    setRecapState('idle');
  };

  useEffect(() => {
    translateAbortRef.current?.abort();
    translateAbortRef.current = null;
    setTranslating(false);
    setTranslationCache({});
    setShowTranslated(false);
    setTranslateError(null);
    if (hadTranslationRef.current) {
      hadTranslationRef.current = false;
      setTranslationNotice('Plan edited — showing English. Re-select your language to re-translate.');
    }
  }, [contentFingerprint]);

  useEffect(() => {
    return () => {
      translateAbortRef.current?.abort();
      recapAbortRef.current?.abort();
      if (audioRef.current) {
        audioRef.current.onended = null;
        audioRef.current.onerror = null;
        audioRef.current.pause();
        audioRef.current = null;
      }
      if (audioUrlRef.current) {
        URL.revokeObjectURL(audioUrlRef.current);
        audioUrlRef.current = null;
      }
    };
  }, []);

  const activeTranslation =
    showTranslated && selectedLang !== 'en-IN'
      ? translationCache[selectedLang] ?? null
      : null;

  const translatedStopsById = useMemo(() => {
    const map = new Map<string, { title: string; note: string }>();
    if (activeTranslation) {
      for (const s of activeTranslation.stops) {
        map.set(s.id, { title: s.title, note: s.note });
      }
    }
    return map;
  }, [activeTranslation]);

  const translatedPackingById = useMemo(() => {
    const map = new Map<string, string>();
    if (activeTranslation) {
      for (const p of activeTranslation.packing) {
        map.set(p.id, p.label);
      }
    }
    return map;
  }, [activeTranslation]);

  const selectedLangOption =
    SUPPORTED_LANGUAGES.find((l) => l.code === selectedLang) ?? SUPPORTED_LANGUAGES[0];

  const displayedLang: LanguageCode =
    translating || showTranslated ? selectedLang : 'en-IN';

  const handleLanguageChange = async (nextLang: LanguageCode) => {
    translateAbortRef.current?.abort();
    translateAbortRef.current = null;
    if (recapState !== 'idle') stopRecap();
    setRecapError(null);
    setRecapScript('');
    setRecapMeta(null);
    setSelectedLang(nextLang);
    setTranslateError(null);
    setTranslationNotice(null);

    if (nextLang === 'en-IN') {
      hadTranslationRef.current = false;
      setShowTranslated(false);
      setTranslating(false);
      return;
    }

    if (translationCache[nextLang]) {
      hadTranslationRef.current = true;
      setShowTranslated(true);
      setTranslating(false);
      return;
    }

    const controller = new AbortController();
    translateAbortRef.current = controller;
    setTranslating(true);
    const res = await translateJournalPlan(
      {
        targetLanguage: nextLang,
        sourceLanguage: 'auto',
        mode: 'modern-colloquial',
        title: englishPlanTitle,
        stops: stops.slice(0, 30).map((s) => ({
          id: s.id,
          title: s.title.slice(0, 160),
          note: s.note ? s.note.slice(0, 400) : '',
        })),
        packing: trip.packingList.slice(0, 40).map((p) => ({
          id: p.id,
          label: p.label.slice(0, 160),
        })),
      },
      controller.signal,
    );
    if (controller.signal.aborted) return;
    setTranslating(false);
    if (res.ok) {
      hadTranslationRef.current = true;
      setTranslationCache((prev) => ({ ...prev, [nextLang]: res.data }));
      setShowTranslated(true);
      const truncParts: string[] = [];
      if (stops.length > 30) truncParts.push(`first 30 of ${stops.length} stops`);
      if (trip.packingList.length > 40) truncParts.push(`first 40 of ${trip.packingList.length} packing items`);
      if (truncParts.length > 0) {
        setTranslationNotice(`Translated ${truncParts.join(' and ')}; remaining entries stay in English.`);
      }
    } else if (res.status !== 499) {
      setShowTranslated(false);
      setTranslateError(res.error);
    }
  };

  useEffect(() => {
    setSelectedLang(preferredLanguage);
    if (preferredLanguage !== 'en-IN') {
      void handleLanguageChange(preferredLanguage);
    } else {
      setShowTranslated(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [preferredLanguage]);

  const handleToggleRecap = async () => {
    if (recapState !== 'idle') {
      stopRecap();
      return;
    }
    const controller = new AbortController();
    recapAbortRef.current = controller;
    setRecapState('loading');
    setRecapError(null);
    setRecapScript('');
    setRecapMeta(null);

    const res = await fetchJournalRecapAudio(
      {
        title: activeTranslation?.title || englishPlanTitle,
        destinationName: destination.name,
        origin: trip.origin,
        days: trip.days,
        travellers: trip.travellers,
        month: trip.month,
        budgetPerPerson:
          budget.totalPerPerson >= 0 && budget.totalPerPerson <= 500000
            ? budget.totalPerPerson
            : null,
        transportMode: transport.mode,
        stayStyle: stay.style,
        language: selectedLang,
        stops: stops.slice(0, 30).map((s) => ({
          day: s.day,
          title: s.title,
          area: s.area,
          time: s.time,
        })),
      },
      controller.signal,
    );
    if (controller.signal.aborted) return;

    if (!res.ok) {
      setRecapState('idle');
      if (res.status !== 499) {
        setRecapError(res.error);
        if (res.script) {
          setRecapScript(res.script);
          setRecapMeta({
            source: res.scriptSource ?? 'template',
            language: selectedLang,
            speaker: '',
            offlinePreview: true,
          });
        }
      }
      return;
    }

    const objectUrl = URL.createObjectURL(res.data.blob);
    audioUrlRef.current = objectUrl;
    const audio = new Audio(objectUrl);
    audioRef.current = audio;
    setRecapScript(res.data.script);
    setRecapMeta({
      source: res.data.source,
      language: res.data.language,
      speaker: res.data.speaker,
      offlinePreview: false,
    });

    audio.onended = () => {
      if (audioRef.current === audio) stopRecap();
    };
    audio.onerror = () => {
      if (audioRef.current === audio) {
        stopRecap();
        setRecapError('Browser could not play the audio recap.');
      }
    };

    try {
      await audio.play();
      if (audioRef.current === audio) {
        setRecapState('playing');
      }
    } catch {
      if (audioRef.current === audio) {
        stopRecap();
        setRecapError('Playback blocked by browser. Click Audio recap again to play.');
      }
    }
  };

  const segments = [
    { label: 'Transit', value: budget.transportPerPerson, color: 'var(--color-ink)' },
    { label: 'Stay', value: budget.stayPerPerson, color: 'var(--color-forest)' },
    { label: 'Activities', value: budget.activitiesPerPerson, color: 'var(--color-accent)' },
    { label: 'Food', value: budget.foodEstimatePerPerson, color: 'var(--color-muted)' },
    { label: 'Buffer', value: budget.bufferPerPerson, color: 'var(--color-sand)' },
  ];

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(formatShareSummary(trip, destination, stops));
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  };

  return (
    <article className="space-y-9 pb-6 print-full">
      {/* 1. Editorial Postcard Hero */}
      <motion.div
        layoutId={`dest-hero-${destination.id}`}
        transition={{ duration: 0.42, ease: [0.22, 1, 0.36, 1] }}
        className="overflow-hidden rounded-[var(--radius-xl)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)]"
      >
        <div className="relative aspect-[16/7.6] min-h-[220px] w-full overflow-hidden bg-[var(--color-surface)]">
          <SafeImage
            src={trip.customCoverImage || destination.heroImage}
            alt={`${destination.name} cover view`}
            className="h-full w-full object-cover"
          />
          <div
            className="absolute inset-0"
            style={{
              background:
                'linear-gradient(to top, rgba(25, 24, 20, 0.78) 0%, rgba(25, 24, 20, 0.18) 52%, rgba(25, 24, 20, 0.08) 100%)',
            }}
          />
          <div className="absolute inset-x-0 bottom-0 flex flex-wrap items-end justify-between gap-4 p-5 sm:p-7 text-[var(--color-paper-raised)]">
            <div>
              <p className="font-eyebrow opacity-90">{destination.coordLabel}</p>
              <h2 className="font-editorial text-[2.9rem] sm:text-[3.9rem] leading-[0.95] mt-1">
                {destination.name}
              </h2>
            </div>
            <div className="text-left sm:text-right font-meta text-[0.72rem] leading-relaxed opacity-95">
              <p>{trip.origin} → {destination.name}</p>
              <p className="flex flex-wrap gap-x-3 sm:justify-end">
                <span>{trip.startDate || trip.month}</span>
                <span>{daysPadded} days</span>
                <span>{trip.travellers} travellers</span>
              </p>
            </div>
          </div>
        </div>

        {/* Save & Share Action Strip */}
        <div className="no-print flex flex-wrap items-center justify-between gap-3 border-t border-[var(--color-border)] bg-[var(--color-paper-raised)] px-5 py-3">
          <button
            type="button"
            onClick={onBackToEdit}
            className="inline-flex h-8 items-center gap-1.5 text-[0.8125rem] font-medium text-[var(--color-ink-secondary)] hover:text-[var(--color-ink)]"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            Edit itinerary
          </button>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={onSaveTrip}
              className={`inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-full)] border px-3.5 text-[0.8125rem] font-medium transition-colors ${
                isSavedTrip
                  ? 'border-[var(--color-forest)] bg-[var(--color-forest-soft)] text-[var(--color-forest-text)]'
                  : 'border-[var(--color-ink)] bg-[var(--color-ink)] text-[var(--color-paper-raised)] hover:bg-[var(--color-forest)] hover:border-[var(--color-forest)]'
              }`}
            >
              <BookmarkCheck className="h-3.5 w-3.5" aria-hidden="true" />
              {isSavedTrip ? 'Saved to trips' : 'Save trip'}
            </button>
            <button
              type="button"
              onClick={handleCopy}
              className="inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] px-3 text-[0.8125rem] text-[var(--color-ink)] hover:border-[var(--color-ink)]"
            >
              {copied ? <Check className="h-3.5 w-3.5 text-[var(--color-forest-text)]" /> : <Copy className="h-3.5 w-3.5" />}
              {copied ? 'Copied' : 'Share text'}
            </button>
            {!trip.startDate && (
              <label className="inline-flex items-center gap-1.5 text-[0.75rem] text-[var(--color-ink-secondary)]">
                Day 1 for calendar
                <input
                  type="date"
                  value={calendarDate}
                  onChange={(e) => setCalendarDate(e.target.value)}
                  className="h-8 rounded-[var(--radius-sm)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] px-2 text-[0.75rem] text-[var(--color-ink)] focus:border-[var(--color-ink)] focus:outline-none"
                />
              </label>
            )}
            <button
              type="button"
              disabled={!trip.startDate && !calendarDate}
              title={
                !trip.startDate && !calendarDate
                  ? 'Pick a Day 1 date to export .ics'
                  : 'Download calendar .ics file'
              }
              onClick={() => downloadCalendarIcs(trip, destination, stops, trip.startDate || calendarDate)}
              className="inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] px-3 text-[0.8125rem] text-[var(--color-ink)] transition-colors hover:border-[var(--color-ink)] disabled:cursor-not-allowed disabled:opacity-45 disabled:hover:border-[var(--color-border-strong)]"
            >
              <CalendarPlus className="h-3.5 w-3.5" aria-hidden="true" />
              Calendar .ics
            </button>
            <button
              type="button"
              onClick={() => window.print()}
              className="inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] px-3 text-[0.8125rem] text-[var(--color-ink)] hover:border-[var(--color-ink)]"
            >
              <Printer className="h-3.5 w-3.5" aria-hidden="true" />
              Print
            </button>
          </div>
        </div>

        {/* Language & Audio Recap Strip */}
        <div className="no-print border-t border-[var(--color-border)] bg-[var(--color-sand-soft)]/75 px-5 py-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2.5">
            <div className="flex flex-wrap items-center gap-2">
              <label className="inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] px-3 text-[0.8125rem] text-[var(--color-ink)]">
                {translating ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-[var(--color-accent-text)]" aria-hidden="true" />
                ) : (
                  <Globe className="h-3.5 w-3.5 text-[var(--color-ink-secondary)]" aria-hidden="true" />
                )}
                <span className="sr-only">Translate plan</span>
                <select
                  value={displayedLang}
                  onChange={(e) => void handleLanguageChange(e.target.value as LanguageCode)}
                  aria-label="Translate plan language"
                  className="bg-transparent pr-1 text-[0.8125rem] font-medium text-[var(--color-ink)] focus:outline-none"
                >
                  {SUPPORTED_LANGUAGES.map((lang) => (
                    <option key={lang.code} value={lang.code}>
                      {lang.code === 'en-IN'
                        ? 'English (Original)'
                        : `${lang.nativeName} · ${lang.name}`}
                    </option>
                  ))}
                </select>
              </label>

              {selectedLang !== 'en-IN' && translationCache[selectedLang] && !translating && (
                <button
                  type="button"
                  onClick={() => setShowTranslated((v) => !v)}
                  className="inline-flex h-8 items-center rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] px-3 text-[0.75rem] font-medium text-[var(--color-ink-secondary)] transition-colors hover:border-[var(--color-ink)] hover:text-[var(--color-ink)]"
                >
                  {showTranslated ? 'Show English' : `Show ${selectedLangOption.name}`}
                </button>
              )}

              {translating && (
                <span
                  role="status"
                  aria-busy="true"
                  aria-live="polite"
                  className="inline-flex items-center gap-2 text-[0.75rem] text-[var(--color-ink-secondary)]"
                >
                  <SkeletonBlock variant="sun" className="h-3 w-20 rounded-[var(--radius-full)]" />
                  <span>Translating into {selectedLangOption.name}…</span>
                </span>
              )}

              {activeTranslation && !translating && (
                <span className="font-meta text-[0.7rem] text-[var(--color-muted)]">
                  {activeTranslation.model}
                </span>
              )}
            </div>

            <button
              type="button"
              onClick={() => void handleToggleRecap()}
              aria-pressed={recapState === 'playing'}
              className={`inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-full)] border px-3.5 text-[0.8125rem] font-medium transition-colors ${
                recapState === 'playing'
                  ? 'border-[var(--color-accent)] bg-[var(--color-accent)] text-[var(--color-accent-ink)]'
                  : 'border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] text-[var(--color-ink)] hover:border-[var(--color-ink)]'
              }`}
            >
              {recapState === 'loading' ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
              ) : recapState === 'playing' ? (
                <Square className="h-3 w-3 fill-current" aria-hidden="true" />
              ) : (
                <Volume2 className="h-3.5 w-3.5" aria-hidden="true" />
              )}
              <span>
                {recapState === 'loading'
                  ? 'Preparing recap…'
                  : recapState === 'playing'
                    ? 'Stop recap'
                    : 'Audio recap'}
              </span>
            </button>
          </div>

          {(translateError || recapError || translationNotice) && (
            <p
              role="status"
              className="mt-2 rounded-[var(--radius-sm)] border border-[var(--color-border-strong)] bg-[var(--color-warning-soft)] px-3 py-1.5 text-[0.75rem] text-[var(--color-warning)]"
            >
              {translateError || recapError || translationNotice}
            </p>
          )}

          {recapScript && (
            <div className="mt-2 rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-paper-raised)] px-3 py-2">
              <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
                <span className="font-eyebrow text-[0.65rem] text-[var(--color-muted)]">
                  {recapMeta?.offlinePreview
                    ? 'Recap script preview (audio offline)'
                    : 'Spoken recap script'}
                </span>
                {recapMeta && (
                  <span className="font-meta text-[0.68rem] text-[var(--color-muted)]">
                    {recapMeta.language}
                    {recapMeta.speaker ? ` · ${recapMeta.speaker}` : ''}
                    {recapMeta.source ? ` · ${recapMeta.source}` : ''}
                  </span>
                )}
              </div>
              <p className="text-[0.8125rem] leading-relaxed text-[var(--color-ink-secondary)]">
                {recapScript}
              </p>
            </div>
          )}
        </div>
      </motion.div>

      {/* 2. Signature Keepsake Trip Plan Pass (inspired by Inspo Itinerary Kit) */}
      <section
        aria-label="Keepsake trip plan pass"
        className="overflow-hidden rounded-[var(--radius-xl)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] shadow-[var(--shadow-subtle)]"
      >
        <div className="grid sm:grid-cols-[1fr_210px]">
          {/* Main Left Itinerary Face */}
          <div className="flex flex-col justify-between gap-5 p-6 sm:p-7">
            <div className="flex items-center justify-between gap-3 border-b border-[var(--color-border)] pb-3 text-[var(--color-ink-secondary)]">
              <span className="font-eyebrow">SAFAR / TRIP PLAN</span>
              <span className="font-eyebrow">{planBadge}</span>
            </div>

            <div className="space-y-1.5">
              <h3 className="font-editorial text-[2.45rem] sm:text-[3.05rem] leading-[1.12] text-[var(--color-ink)]">
                {activeTranslation?.title || englishPlanTitle}
              </h3>
              <p className="text-[0.9375rem] text-[var(--color-ink-secondary)] max-w-[52ch]">
                {destination.tagline}
              </p>
            </div>

            <div className="grid grid-cols-2 gap-x-4 gap-y-3 border-t border-[var(--color-border)] pt-4 sm:grid-cols-3 md:grid-cols-4">
              {days.slice(0, 4).map((day) => (
                <div key={day}>
                  <p className="font-eyebrow text-[var(--color-muted)]">
                    DAY {String(day).padStart(2, '0')}
                  </p>
                  <p className="mt-1 text-[0.875rem] font-medium text-[var(--color-ink)] leading-snug">
                    {shortHighlight(stops, day)}
                  </p>
                </div>
              ))}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--color-border)] pt-3.5 text-[var(--color-ink)]">
              <div className="inline-flex items-baseline gap-2.5">
                <SafarLogo size="sm" />
                <span className="text-[0.75rem] text-[var(--color-ink-secondary)]">
                  Travel that plans itself
                </span>
              </div>
              <span className="font-eyebrow text-[var(--color-muted)]">
                {countryTag} / {daysPadded}
              </span>
            </div>
          </div>

          {/* Perforated Vertical Tear-Off Sunwash Stub */}
          <div className="safar-sunwash-stub relative flex flex-col justify-between gap-4 border-t border-dashed border-[var(--color-ink)]/30 p-5 sm:border-l sm:border-t-0">
            <div>
              <p className="font-eyebrow text-[var(--color-ink)]/70">DESTINATION</p>
              <p className="font-editorial mt-1 text-[3.5rem] leading-[0.88] text-[var(--color-ink)]">
                {destCode}
              </p>
              <p className="font-eyebrow mt-2 text-[var(--color-ink)]/75">
                {destination.region}{countryLabel && countryLabel !== destination.region ? ` / ${countryLabel}` : ''}
              </p>
            </div>

            <div className="my-1 flex justify-center sm:justify-start">
              <RouteSunEmblem />
            </div>

            <div className="flex items-center justify-between border-t border-[var(--color-ink)]/18 pt-2.5 text-[var(--color-ink)]">
              <span className="font-eyebrow">{daysPadded} DAYS</span>
              <span className="font-eyebrow">{trip.travellers} PAX</span>
            </div>
          </div>
        </div>
      </section>

      {/* 3. Budget Breakdown — clean hairline editorial section */}
      <section className="space-y-4">
        <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[var(--color-border)] pb-3">
          <div>
            <p className="font-eyebrow text-[var(--color-muted)]">BUDGET / ESTIMATE</p>
            <h3 className="font-editorial mt-0.5 text-[1.95rem] leading-none text-[var(--color-ink)]">
              Estimated expenditure
            </h3>
          </div>
          <div className="text-left sm:text-right">
            <p className="font-editorial text-[2.2rem] leading-none text-[var(--color-ink)]">
              {formatINR(budget.totalPerPerson)}
              <span className="ml-1.5 font-sans text-[0.8125rem] font-normal text-[var(--color-ink-secondary)]">
                / person
              </span>
            </p>
            <p className="font-meta mt-1 text-[0.75rem] text-[var(--color-ink-secondary)]">
              {formatINR(budget.groupTotal)} group total ({trip.travellers})
            </p>
          </div>
        </div>

        <div className="flex h-2.5 w-full overflow-hidden rounded-[var(--radius-full)] bg-[var(--color-surface)]">
          {segments.map((seg) => (
            <div
              key={seg.label}
              style={{
                width: `${(seg.value / Math.max(budget.totalPerPerson, 1)) * 100}%`,
                backgroundColor: seg.color,
              }}
              title={`${seg.label}: ${formatINR(seg.value)}`}
            />
          ))}
        </div>

        <div className="flex flex-wrap gap-x-6 gap-y-2 text-[0.8125rem]">
          {segments.map((seg) => (
            <div key={seg.label} className="inline-flex items-center gap-2">
              <span
                className="inline-block h-2.5 w-2.5 rounded-full"
                style={{ backgroundColor: seg.color }}
                aria-hidden="true"
              />
              <span className="text-[var(--color-ink-secondary)]">{seg.label}</span>
              <span className="font-meta text-[var(--color-ink)]">{formatINR(seg.value)}</span>
            </div>
          ))}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 text-[0.75rem] text-[var(--color-ink-secondary)]">
          <p>
            {pricingProvenance?.source ?? 'Estimated planning ranges'} for {transport.label} and {stay.name}. Verify live pricing prior to booking.
          </p>
          {pricingProvenance && (
            <PriceSourceBadge provenance={pricingProvenance} showFreshness compact />
          )}
        </div>
      </section>

      {/* 4. Travel Timeline */}
      <section className="space-y-4 border-t border-[var(--color-border)] pt-7">
        <div>
          <p className="font-eyebrow text-[var(--color-muted)]">SCHEDULE / {trip.month}</p>
          <h3 className="font-editorial mt-0.5 text-[1.95rem] leading-none text-[var(--color-ink)]">
            Travel timeline
          </h3>
        </div>
        <div className="grid gap-7 md:grid-cols-2">
          {days.map((day) => (
            <div key={day} className="space-y-3">
              <h4 className="font-eyebrow border-b border-[var(--color-border-strong)] pb-1.5 text-[var(--color-ink)]">
                DAY {String(day).padStart(2, '0')}
              </h4>
              <ol className="space-y-3">
                {stops
                  .filter((s) => s.day === day)
                  .map((stop) => {
                    const trStop = translatedStopsById.get(stop.id);
                    return (
                      <li key={stop.id} className="grid grid-cols-[58px_1fr] gap-3 text-[0.8125rem]">
                        <span className="font-meta text-[var(--color-ink-secondary)]">{stop.time}</span>
                        <div>
                          <p className="font-medium text-[var(--color-ink)]">
                            {trStop?.title || stop.title}
                          </p>
                          {trStop?.note && (
                            <p className="mt-0.5 text-[0.75rem] leading-snug text-[var(--color-ink-secondary)]">
                              {trStop.note}
                            </p>
                          )}
                          <p className="font-meta mt-0.5 text-[0.72rem] text-[var(--color-muted)]">
                            {stop.duration} · {stop.costPerPerson > 0 ? `${formatINR(stop.costPerPerson)} est.` : 'Free'}
                          </p>
                        </div>
                      </li>
                    );
                  })}
              </ol>
            </div>
          ))}
        </div>
      </section>

      {/* 5. Selected Experiences */}
      <section className="space-y-4 border-t border-[var(--color-border)] pt-7">
        <div>
          <p className="font-eyebrow text-[var(--color-muted)]">CURATED STOPS / {String(selectedExps.length).padStart(2, '0')}</p>
          <h3 className="font-editorial mt-0.5 text-[1.95rem] leading-none text-[var(--color-ink)]">
            Selected experiences
          </h3>
        </div>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {selectedExps.map((exp, idx) => (
            <div
              key={exp.id}
              className="overflow-hidden rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-paper-raised)]"
            >
              <div className="relative aspect-[16/10] w-full overflow-hidden bg-[var(--color-surface)]">
                <SafeImage src={exp.image} alt={exp.title} className="h-full w-full object-cover" />
                <span className="font-meta absolute left-2.5 top-2.5 rounded-full bg-[var(--color-paper-raised)]/92 px-2 py-0.5 text-[0.6875rem] font-medium text-[var(--color-ink)]">
                  {String(idx + 1).padStart(2, '0')}
                </span>
              </div>
              <div className="p-3.5">
                <p className="text-[0.875rem] font-medium text-[var(--color-ink)] leading-snug">
                  {exp.title}
                </p>
                <p className="mt-1 font-meta text-[0.72rem] text-[var(--color-ink-secondary)]">
                  {exp.duration} · {exp.costLabel}
                </p>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* 6. Interactive Packing Checklist */}
      <section className="space-y-4 border-t border-[var(--color-border)] pt-7">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <p className="font-eyebrow text-[var(--color-muted)]">ESSENTIALS / CHECKLIST</p>
            <h3 className="font-editorial mt-0.5 text-[1.95rem] leading-none text-[var(--color-ink)]">
              Packing list
            </h3>
          </div>
          <span className="font-meta text-[0.75rem] text-[var(--color-forest-text)]">
            {packedCount} / {trip.packingList.length} packed
          </span>
        </div>

        <div className="grid gap-2.5 sm:grid-cols-2">
          {trip.packingList.map((item) => (
            <label
              key={item.id}
              className={`flex cursor-pointer items-start gap-2.5 rounded-[var(--radius-md)] border px-3.5 py-2.5 transition-colors ${
                item.checked
                  ? 'border-[var(--color-forest)]/45 bg-[var(--color-forest-soft)]/70'
                  : 'border-[var(--color-border)] bg-[var(--color-paper-raised)]'
              }`}
            >
              <input
                type="checkbox"
                checked={item.checked}
                onChange={() => onTogglePacking(item.id)}
                className="mt-1 h-4 w-4 accent-[var(--color-forest)]"
              />
              <span className="min-w-0">
                <span
                  className={`block text-[0.875rem] ${
                    item.checked ? 'line-through text-[var(--color-ink-secondary)]' : 'text-[var(--color-ink)]'
                  }`}
                >
                  {translatedPackingById.get(item.id) || item.label}
                </span>
                {item.reason && (
                  <span className="block text-[0.75rem] text-[var(--color-ink-secondary)]">
                    {item.reason}
                  </span>
                )}
              </span>
            </label>
          ))}
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (!newItem.trim()) return;
            onAddPackingItem(newItem.trim());
            setNewItem('');
          }}
          className="no-print flex max-w-[520px] items-center gap-2"
        >
          <input
            type="text"
            value={newItem}
            onChange={(e) => setNewItem(e.target.value)}
            placeholder="Add an item to pack..."
            aria-label="Add packing item"
            className="h-9 flex-1 rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)] px-4 text-[0.875rem]"
          />
          <DictateButton
            language={selectedLang}
            sessionId={sessionId}
            compact
            label="Dictate packing item"
            onResult={(text) => setNewItem((prev) => (prev ? `${prev.trim()} ${text}` : text))}
          />
          <button
            type="submit"
            disabled={!newItem.trim()}
            className="inline-flex h-9 items-center gap-1 rounded-[var(--radius-full)] bg-[var(--color-ink)] px-4 text-[0.8125rem] font-medium text-[var(--color-paper-raised)] hover:bg-[var(--color-accent)] hover:text-[var(--color-ink)] disabled:opacity-40"
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            Add
          </button>
        </form>
      </section>

      {/* 7. Travel Story Studio — Sarvam Content Studio (Consented Cloning + Cost-Guarded Dubbing) */}
      <TravelStoryStudio
        sessionId={sessionId}
        language={selectedLang}
        journalSummaryText={`${englishPlanTitle} ${destination.tagline} From ${trip.origin} for ${trip.travellers} travellers in ${trip.month}. Estimated ${formatINR(budget.totalPerPerson)} per person. Highlights: ${stops.slice(0, 6).map((s) => s.title).join(', ')}.`}
      />

      {/* 8. Group Trip Brief — Sarvam Cowork Managed Agent + Tool Trace + WhatsApp Draft */}
      <CoworkBriefPanel
        sessionId={sessionId}
        travellersCount={trip.travellers}
        language={selectedLang}
        destinationName={destination.name}
      />
    </article>
  );
}
