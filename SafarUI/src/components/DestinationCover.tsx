import { useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { Check, Images, Sparkles } from 'lucide-react';
import type { DestinationProfile, WeatherProfile } from '../types/trip';
import { DEFAULT_DESTINATION_IMAGE, SafeImage } from './PriceSourceBadge';

interface DestinationCoverProps {
  destination: DestinationProfile;
  coverImage: string;
  weather: WeatherProfile | null;
  month: string;
  onSelectCover: (url: string) => void;
  compact?: boolean;
}

const IMAGE_LABELS: Record<string, string> = {
  '/images/rishikesh-hero.jpg': 'Lakshman Jhula dawn',
  '/images/rishikesh-trek.jpg': 'Garhwal ridge trail',
  '/images/rishikesh-rafting.jpg': 'Emerald river rapids',
  '/images/rishikesh-food.jpg': 'Kulhad chai morning',
  '/images/rishikesh-stay.jpg': 'Ram Jhula calm',
  '/images/landour.jpg': 'Himalayan mist',
  '/images/jaipur.jpg': 'Amber stepwell',
  '/images/kasol.jpg': 'Parvati valley',
  '/images/gokarna.jpg': 'Om Beach tide',
  '/images/tokyo.svg': 'Tokyo skyline',
  '/images/udaipur.jpg': 'Lake Pichola',
};

function labelForCover(url: string, destinationName: string, index?: number): string {
  if (IMAGE_LABELS[url]) return IMAGE_LABELS[url];
  if (index !== undefined) return `${destinationName} view ${index + 1}`;
  return `${destinationName} cover`;
}

export function DestinationCover({
  destination,
  coverImage,
  weather,
  month,
  onSelectCover,
  compact = false,
}: DestinationCoverProps) {
  const [pickerOpen, setPickerOpen] = useState(false);
  const desiredCover =
    coverImage?.trim() || destination.heroImage?.trim() || DEFAULT_DESTINATION_IMAGE;
  const fallbackCover = destination.heroImage?.trim() || DEFAULT_DESTINATION_IMAGE;
  const [resolvedCover, setResolvedCover] = useState(desiredCover);
  const [coverLoaded, setCoverLoaded] = useState(false);
  const imgRef = useRef<HTMLImageElement | null>(null);

  useEffect(() => {
    setResolvedCover(desiredCover);
    const el = imgRef.current;
    if (el && el.complete && el.naturalWidth > 0 && el.getAttribute('src') === desiredCover) {
      setCoverLoaded(true);
    } else {
      setCoverLoaded(false);
    }
  }, [desiredCover]);

  useEffect(() => {
    const el = imgRef.current;
    if (el && el.complete && el.naturalWidth > 0 && el.getAttribute('src') === resolvedCover) {
      setCoverLoaded(true);
    }
  }, [resolvedCover]);

  useEffect(() => {
    if (coverLoaded) return;
    const timer = window.setTimeout(() => {
      if (resolvedCover !== DEFAULT_DESTINATION_IMAGE) {
        setResolvedCover(
          resolvedCover !== fallbackCover ? fallbackCover : DEFAULT_DESTINATION_IMAGE
        );
      } else {
        setCoverLoaded(true);
      }
    }, 6000);
    return () => window.clearTimeout(timer);
  }, [coverLoaded, resolvedCover, fallbackCover]);

  const isDefaultAi = coverImage === destination.heroImage;
  const gallery =
    destination.galleryImages.length > 0
      ? destination.galleryImages
      : [fallbackCover];
  const weatherSourceLabel =
    weather?.provenance?.provider ??
    weather?.source ??
    (weather?.confidence === 'sample' ? 'Seasonal sample' : 'Weather forecast');

  return (
    <motion.div
      layoutId={`dest-hero-${destination.id}`}
      className="relative w-full min-w-0 max-w-full overflow-hidden rounded-[var(--radius-xl)] border border-[var(--color-border)] bg-[var(--color-surface)]"
    >
      <div
        className={`relative flex w-full flex-col justify-between overflow-hidden p-4 sm:p-5 ${
          compact ? 'min-h-[180px] sm:aspect-[16/5.8]' : 'min-h-[260px] sm:aspect-[16/7.4]'
        }`}
      >
        {!coverLoaded && (
          <div aria-hidden="true" className="safar-skeleton pointer-events-none absolute inset-0 z-0" />
        )}
        <motion.img
          ref={imgRef}
          key={resolvedCover}
          src={resolvedCover}
          alt={`${destination.name}, ${destination.region}`}
          loading="eager"
          decoding="async"
          onLoad={() => setCoverLoaded(true)}
          onError={() => {
            if (resolvedCover !== fallbackCover) {
              setResolvedCover(fallbackCover);
            } else if (resolvedCover !== DEFAULT_DESTINATION_IMAGE) {
              setResolvedCover(DEFAULT_DESTINATION_IMAGE);
            } else {
              setCoverLoaded(true);
            }
          }}
          initial={{ opacity: 0, scale: 1.02 }}
          animate={{ opacity: coverLoaded ? 1 : 0, scale: 1 }}
          transition={{ duration: 0.35, ease: [0.22, 1, 0.36, 1] }}
          className="absolute inset-0 z-[1] h-full w-full object-cover"
        />

        {/* Soft calibrated warm-obsidian gradient scrim for crisp legibility */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 z-[2]"
          style={{
            background:
              'linear-gradient(to top, rgba(25, 24, 20, 0.84) 0%, rgba(25, 24, 20, 0.3) 52%, rgba(25, 24, 20, 0.16) 100%)',
          }}
        />

        {/* Top-right AI Cover Indicator & Swap Trigger (in normal flow so it never overlaps title on mobile) */}
        {gallery.length > 1 && (
        <div className="no-print relative z-20 flex flex-col items-end gap-2">
          <button
            type="button"
            onClick={() => setPickerOpen((v) => !v)}
            className="inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-full)] border border-[var(--color-paper-raised)]/30 bg-[var(--color-ink)]/58 px-3 text-[0.75rem] font-medium text-[var(--color-paper-raised)] backdrop-blur-sm transition-colors hover:bg-[var(--color-ink)]/80"
          >
            {isDefaultAi ? (
              <Sparkles className="h-3.5 w-3.5 text-[var(--color-accent)]" aria-hidden="true" />
            ) : (
              <Images className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            <span>{isDefaultAi ? 'AI cover' : 'Cover'}</span>
          </button>

          <AnimatePresence>
            {pickerOpen && (
              <motion.div
                initial={{ opacity: 0, y: -6, scale: 0.97 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                exit={{ opacity: 0, y: -4, scale: 0.97 }}
                transition={{ duration: 0.18 }}
                className="safar-glass-strong w-[248px] rounded-[var(--radius-lg)] p-2.5"
              >
                <p className="px-1 pb-2 text-[0.72rem] text-[var(--color-ink-secondary)]">
                  Safar chose <strong className="text-[var(--color-ink)]">{labelForCover(destination.heroImage, destination.name)}</strong>. Swap cover:
                </p>
                <div className="grid grid-cols-2 gap-1.5">
                  {gallery.slice(0, 4).map((url, idx) => {
                    const active = url === coverImage;
                    return (
                      <button
                        key={url}
                        type="button"
                        onClick={() => {
                          onSelectCover(url);
                          setPickerOpen(false);
                        }}
                        className={`relative overflow-hidden rounded-[var(--radius-sm)] border text-left ${
                          active ? 'border-[var(--color-accent)]' : 'border-[var(--color-border)]'
                        }`}
                      >
                        <SafeImage
                          src={url}
                          alt={labelForCover(url, destination.name, idx)}
                          className="aspect-[16/10] w-full object-cover"
                        />
                        {active && (
                          <span className="absolute right-1 top-1 inline-flex h-4 w-4 items-center justify-center rounded-full bg-[var(--color-accent)] text-[var(--color-accent-ink)]">
                            <Check className="h-2.5 w-2.5" aria-hidden="true" />
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
        )}

        {/* Bottom-aligned Editorial Title & Essential Context */}
        <div className="relative z-10 mt-6 flex flex-wrap items-end justify-between gap-3 text-[var(--color-paper-raised)]">
          <div className="min-w-0 max-w-[54ch]">
            <p className="font-eyebrow opacity-85">
              {destination.region} · {destination.coordLabel}
            </p>
            <h1
              className="font-editorial mt-1 leading-[0.95]"
              style={{ fontSize: compact ? 'clamp(2.2rem, 3.2vw, 2.8rem)' : 'clamp(2.75rem, 4.2vw, 3.9rem)' }}
            >
              {destination.name}
            </h1>
            {!compact && (
              <p className="mt-1.5 text-[0.875rem] opacity-92 leading-snug">
                {destination.tagline}
              </p>
            )}
          </div>

          {weather && (
            <div className="shrink-0 rounded-[var(--radius-md)] border border-[var(--color-paper-raised)]/22 bg-[var(--color-ink)]/55 px-3 py-1.5 backdrop-blur-xs text-[0.75rem]">
              <p className="font-meta font-medium">
                {weather.tempLow}° to {weather.tempHigh}°C
              </p>
              <p className="font-eyebrow text-[0.625rem] opacity-85 mt-0.5">
                {weather.monthLabel || month} · {weatherSourceLabel}
              </p>
            </div>
          )}
        </div>
        {destination.photoAttribution && !compact && (
          <p className="relative z-10 mt-1 text-right font-meta text-[0.625rem] text-[var(--color-paper-raised)]/65">
            {destination.photoAttribution}
          </p>
        )}
      </div>
    </motion.div>
  );
}
