import { useEffect, useRef, useState, type ImgHTMLAttributes } from 'react';
import type { DataConfidence, Provenance, ProvenanceStatus } from '../types/trip';

export const DEFAULT_DESTINATION_IMAGE = '/images/destination-default.svg';

const BADGE_META: Record<
  ProvenanceStatus,
  { label: string; className: string }
> = {
  live: {
    label: 'Live',
    className:
      'border-[var(--color-forest)]/35 bg-[var(--color-forest-soft)] text-[var(--color-forest-text)]',
  },
  sandbox: {
    label: 'Sandbox',
    className:
      'border-[var(--color-border-strong)] bg-[var(--color-warning-soft)] text-[var(--color-warning)]',
  },
  open: {
    label: 'Open data',
    className:
      'border-[var(--color-border-strong)] bg-[var(--color-sand-soft)] text-[var(--color-ink-secondary)]',
  },
  estimate: {
    label: 'Estimate',
    className:
      'border-[var(--color-border)] bg-[var(--color-surface)] text-[var(--color-muted)]',
  },
  unavailable: {
    label: 'Unavailable',
    className:
      'border-[var(--color-border-strong)] bg-[var(--color-warning-soft)] text-[var(--color-warning)]',
  },
};

export function resolveProvenanceStatus(input: {
  provenance?: Provenance;
  confidence?: DataConfidence;
  available?: boolean;
}): ProvenanceStatus {
  if (input.available === false) return 'unavailable';
  if (input.provenance) {
    if (input.provenance.isSandbox && input.provenance.status === 'live') {
      return 'sandbox';
    }
    return input.provenance.status;
  }
  if (input.confidence === 'verified') return 'live';
  return 'estimate';
}

export function formatFreshness(iso?: string): string {
  if (!iso) return '';
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return '';
  const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
  if (diffSec < 60) return 'just now';
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  const diffDay = Math.floor(diffHr / 24);
  return `${diffDay}d ago`;
}

export function formatProvenanceShort(input: {
  provenance?: Provenance;
  confidence?: DataConfidence;
  available?: boolean;
  source?: string;
  retrievedAt?: string;
}): string {
  const status = resolveProvenanceStatus(input);
  const label = BADGE_META[status].label;
  const provider = input.provenance?.provider ?? input.source;
  const fresh = formatFreshness(input.provenance?.retrievedAt ?? input.retrievedAt);
  return [label, provider, fresh].filter(Boolean).join(' · ');
}

interface PriceSourceBadgeProps {
  provenance?: Provenance;
  confidence?: DataConfidence;
  available?: boolean;
  source?: string;
  retrievedAt?: string;
  showProvider?: boolean;
  showFreshness?: boolean;
  compact?: boolean;
  inverted?: boolean;
  className?: string;
}

export function PriceSourceBadge({
  provenance,
  confidence,
  available,
  source,
  retrievedAt,
  showProvider = true,
  showFreshness = true,
  compact = false,
  inverted = false,
  className = '',
}: PriceSourceBadgeProps) {
  const status = resolveProvenanceStatus({ provenance, confidence, available });
  const meta = BADGE_META[status];
  const provider = provenance?.provider ?? source;
  const fresh = showFreshness ? formatFreshness(provenance?.retrievedAt ?? retrievedAt) : '';
  const titleParts = [
    provenance?.source,
    provenance?.disclaimer,
    provenance?.isSandbox ? 'Sandbox test data — not a real bookable fare.' : undefined,
    provenance?.currencyOriginal && provenance?.priceOriginal !== undefined
      ? `Original: ${provenance.currencyOriginal} ${provenance.priceOriginal}`
      : undefined,
  ].filter(Boolean);

  return (
    <span
      title={titleParts.length > 0 ? titleParts.join(' — ') : meta.label}
      className={`inline-flex max-w-full flex-wrap items-center gap-1 rounded-[var(--radius-full)] border font-meta ${
        compact ? 'px-2 py-0.5 text-[0.65rem]' : 'px-2.5 py-0.5 text-[0.6875rem]'
      } font-medium ${
        inverted
          ? 'border-current/28 bg-transparent text-current'
          : meta.className
      } ${className}`}
    >
      <span>{meta.label}</span>
      {showProvider && provider && (
        <span className="opacity-80">· {provider}</span>
      )}
      {fresh && (
        <span className="opacity-70">· {fresh}</span>
      )}
    </span>
  );
}

export function isIndiaDestination(country?: string, countryCode?: string): boolean {
  if (countryCode) return countryCode.toUpperCase() === 'IN';
  if (!country) return true;
  return /^india$/i.test(country.trim());
}

export function buildBookingDeepLinks(params: {
  origin: string;
  destinationName: string;
  country?: string;
  countryCode?: string;
  startDate?: string | null;
  travellers?: number;
}): { label: string; href: string }[] {
  const inIndia = isIndiaDestination(params.country, params.countryCode);
  const links: { label: string; href: string }[] = [];
  if (inIndia) {
    links.push({ label: 'Check trains (IRCTC)', href: 'https://www.irctc.co.in/nget/train-search' });
    links.push({ label: 'Check buses (redBus)', href: 'https://www.redbus.in/' });
  }
  const flightQuery = encodeURIComponent(
    `flights from ${params.origin} to ${params.destinationName}${params.startDate ? ` on ${params.startDate}` : ''}`
  );
  links.push({
    label: 'Check flights',
    href: `https://www.google.com/travel/flights?q=${flightQuery}`,
  });
  return links;
}

export function buildStaySearchUrl(params: {
  destinationName: string;
  stayUrl?: string;
  startDate?: string | null;
  travellers?: number;
}): string {
  if (params.stayUrl) return params.stayUrl;
  const query = new URLSearchParams({ ss: params.destinationName });
  if (params.startDate) query.set('checkin', params.startDate);
  if (params.travellers) query.set('group_adults', String(params.travellers));
  return `https://www.booking.com/searchresults.html?${query.toString()}`;
}

export const DEFAULT_IMAGE_TIMEOUT_MS = 6000;

interface SafeImageProps extends Omit<ImgHTMLAttributes<HTMLImageElement>, 'src'> {
  src?: string | null;
  fallbackSrc?: string;
  timeoutMs?: number;
}

export function SafeImage({
  src,
  fallbackSrc = DEFAULT_DESTINATION_IMAGE,
  timeoutMs = DEFAULT_IMAGE_TIMEOUT_MS,
  alt,
  className = '',
  onLoad,
  onError,
  ...rest
}: SafeImageProps) {
  const targetSrc = src?.trim() || fallbackSrc;
  const [resolved, setResolved] = useState(targetSrc);
  const [loaded, setLoaded] = useState(false);
  const imgRef = useRef<HTMLImageElement | null>(null);

  useEffect(() => {
    setResolved(targetSrc);
  }, [targetSrc]);

  useEffect(() => {
    // Avoid shimmer flash for images already decoded in the browser cache.
    const el = imgRef.current;
    setLoaded(Boolean(el && el.complete && el.naturalWidth > 0 && el.getAttribute('src') === resolved));
  }, [resolved]);

  useEffect(() => {
    if (loaded) return;
    const timer = window.setTimeout(() => {
      if (resolved !== fallbackSrc) {
        setResolved(fallbackSrc);
      } else {
        setLoaded(true);
      }
    }, timeoutMs);
    return () => window.clearTimeout(timer);
  }, [loaded, resolved, fallbackSrc, timeoutMs]);

  return (
    <span className="relative block h-full w-full overflow-hidden">
      {!loaded && (
        <span aria-hidden="true" className="safar-skeleton absolute inset-0" />
      )}
      <img
        {...rest}
        ref={imgRef}
        src={resolved}
        alt={alt}
        className={`${className} safar-img-fade ${loaded ? 'opacity-100 scale-100' : 'opacity-0 scale-[1.015]'}`}
        onLoad={(e) => {
          setLoaded(true);
          onLoad?.(e);
        }}
        onError={(e) => {
          if (resolved !== fallbackSrc) {
            setResolved(fallbackSrc);
          } else {
            setLoaded(true);
          }
          onError?.(e);
        }}
      />
    </span>
  );
}
