import { useEffect, useRef } from 'react';
import { motion } from 'motion/react';
import { ArrowRight, ExternalLink, Sparkles } from 'lucide-react';
import type { TransportMode, TransportOption } from '../types/trip';
import { TransitEmblem } from './DimensionalIcons';
import { PriceSourceBadge, resolveProvenanceStatus } from './PriceSourceBadge';
import { formatINR } from '../services/budget';

interface TransitTicketProps {
  transport: TransportOption;
  options: TransportOption[];
  originName: string;
  destName: string;
  travellers: number;
  highlightChanged?: boolean;
  activeTargetId?: string | null;
  onSelectMode: (mode: TransportMode) => void;
  savesNight?: boolean;
}

const KNOWN_HUB_CODES: Record<string, string> = {
  Delhi: 'DEL',
  'Delhi ISBT': 'ISBT',
  'New Delhi Jn': 'NDLS',
  'Delhi IGI (T3)': 'DEL',
  'Delhi NZM': 'NZM',
  'Delhi Majnu Ka Tila': 'MKT',
  'Delhi Jn': 'DLI',
  'Jaipur Jn': 'JP',
  'Udaipur City': 'UDZ',
};

function codeOf(label: string, fallback: string): string {
  const iataMatch = label.match(/\(([A-Z]{3})\)/);
  if (iataMatch) return iataMatch[1];
  if (KNOWN_HUB_CODES[label]) return KNOWN_HUB_CODES[label];
  const clean = (label || fallback).replace(/[^A-Za-z]/g, '');
  return (clean.slice(0, 3) || fallback.slice(0, 3) || 'SRC').toUpperCase();
}

/** Deterministic crisp barcode bars (sample pass visual) */
function SampleBarcode({ seed }: { seed: string }) {
  const widths = Array.from({ length: 18 }, (_, i) => {
    const ch = seed.charCodeAt(i % seed.length);
    return (ch + i * 7) % 3 === 0 ? 3 : (ch + i) % 2 === 0 ? 2 : 1;
  });
  return (
    <div className="flex items-stretch gap-[2px] h-9" aria-hidden="true">
      {widths.map((w, i) => (
        <span
          key={i}
          className="bg-[var(--color-ink)] rounded-[1px]"
          style={{ width: `${w}px`, opacity: i % 5 === 0 ? 0.55 : 0.9 }}
        />
      ))}
    </div>
  );
}

/** Compact deterministic sample QR matrix for rail pass stub */
function SampleQrMatrix({ seed }: { seed: string }) {
  const cells = Array.from({ length: 36 }, (_, i) => {
    const v = (seed.charCodeAt(i % seed.length) * (i + 3)) % 7;
    return v < 3 || i < 3 || i === 6 || i === 29 || i === 35;
  });
  return (
    <div
      className="grid grid-cols-6 gap-[2px] p-1 rounded-[4px] border border-[var(--color-border-strong)] bg-[var(--color-canvas)]"
      aria-hidden="true"
    >
      {cells.map((on, idx) => (
        <span
          key={idx}
          className={`h-[5px] w-[5px] rounded-[1px] ${on ? 'bg-[var(--color-ink)]' : 'bg-transparent'}`}
        />
      ))}
    </div>
  );
}

export function TransitTicket({
  transport,
  options,
  originName,
  destName,
  travellers,
  highlightChanged = false,
  activeTargetId = null,
  onSelectMode,
  savesNight = false,
}: TransitTicketProps) {
  const cardRef = useRef<HTMLDivElement | null>(null);
  const isHighlighted = highlightChanged || activeTargetId === transport.id;
  const provStatus = resolveProvenanceStatus(transport);
  const isUnavailable = provStatus === 'unavailable';
  const originCode = codeOf(transport.originHub, originName);
  const destCode = codeOf(transport.destinationHub, destName);

  useEffect(() => {
    if (activeTargetId === transport.id) {
      cardRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  }, [activeTargetId, transport.id]);

  // Per-mode visual identity derived strictly from transport fields (never fabricated hubs/seats)
  const stopsText =
    transport.stops === undefined
      ? 'Check live'
      : transport.stops === 0
        ? 'Non-stop'
        : `${transport.stops} ${transport.stops === 1 ? 'stop' : 'stops'}`;

  const theme = {
    flight: {
      badge: 'Flight pass',
      headerBg: 'var(--color-ink)',
      headerInk: 'var(--color-canvas)',
      tag: transport.serviceNumber || 'Air',
      refLabel: 'Carrier',
      refVal: transport.carrier || transport.label.split('·')[0].trim(),
      slotLabel: 'Departs',
      slotVal: transport.departure || 'Check live',
      seatLabel: 'Stops',
      seatVal: stopsText,
    },
    train: {
      badge: 'Rail ticket',
      headerBg: 'var(--color-forest)',
      headerInk: 'var(--color-forest-ink)',
      tag: transport.serviceNumber || 'Rail',
      refLabel: 'Service',
      refVal: transport.serviceNumber || transport.carrier || 'Rail route',
      slotLabel: 'Departs',
      slotVal: transport.departure || 'Check live',
      seatLabel: 'Arrives',
      seatVal: transport.arrival || 'Check live',
    },
    bus: {
      badge: 'Intercity bus pass',
      headerBg: 'var(--color-accent)',
      headerInk: 'var(--color-accent-ink)',
      tag: transport.carrier || 'Coach',
      refLabel: 'Pickup',
      refVal: transport.originHub || originName,
      slotLabel: 'Departs',
      slotVal: transport.departure || 'Check live',
      seatLabel: 'Overnight',
      seatVal: savesNight ? 'Saves 1n' : transport.duration || 'Direct',
    },
    cab: {
      badge: 'Private road pass',
      headerBg: 'var(--color-sand)',
      headerInk: 'var(--color-ink)',
      tag: 'Road',
      refLabel: 'Vehicle',
      refVal: transport.carrier || 'Private cab',
      slotLabel: 'Split',
      slotVal: `${travellers} ${travellers === 1 ? 'person' : 'ways'}`,
      seatLabel: 'Group total',
      seatVal: isUnavailable
        ? 'Unavailable'
        : formatINR(transport.costPerPersonRoundTrip * travellers),
    },
  }[transport.mode];

  const notchStyle = {
    backgroundColor: 'var(--color-canvas)',
    borderColor: isHighlighted ? 'var(--color-accent)' : 'var(--color-border-strong)',
  };

  return (
    <div className="space-y-2.5">
      {/* Compact mode selector cards so travellers compare at a glance */}
      {options.length > 1 && (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {options.map((opt) => {
            const active = opt.mode === transport.mode;
            const optStatus = resolveProvenanceStatus(opt);
            const pricedOptions = options.filter((o) => o.available !== false && o.costPerPersonRoundTrip > 0);
            const lowestCost = pricedOptions.length > 0
              ? Math.min(...pricedOptions.map((o) => o.costPerPersonRoundTrip))
              : Infinity;
            const isCheapest = opt.available !== false && opt.costPerPersonRoundTrip === lowestCost;
            return (
              <button
                key={opt.id}
                type="button"
                onClick={() => onSelectMode(opt.mode)}
                className={`flex items-center gap-2 rounded-[var(--radius-md)] border px-2.5 py-2 text-left transition-colors ${
                  active || activeTargetId === opt.id
                    ? 'border-[var(--color-ink)] bg-[var(--color-paper-raised)] shadow-[var(--shadow-subtle)]'
                    : 'border-[var(--color-border)] bg-[var(--color-surface)]/55 hover:border-[var(--color-border-strong)]'
                }`}
              >
                <TransitEmblem mode={opt.mode} size={28} />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-1">
                    <span className="truncate text-[0.78rem] font-medium capitalize text-[var(--color-ink)]">
                      {opt.mode}
                    </span>
                    {isCheapest && (
                      <span className="h-1.5 w-1.5 rounded-full bg-[var(--color-accent)] shrink-0" title="Lowest fare" />
                    )}
                  </div>
                  <p className="font-meta text-[0.7rem] text-[var(--color-ink-secondary)]">
                    {optStatus === 'unavailable'
                      ? 'N/A'
                      : `${formatINR(opt.costPerPersonRoundTrip)}${optStatus === 'live' ? ' · live' : optStatus === 'sandbox' ? ' · test' : ''}`}
                  </p>
                </div>
              </button>
            );
          })}
        </div>
      )}

      {/* Realistic side-notched, mode-distinct transit ticket */}
      <motion.div
        ref={cardRef}
        key={transport.id}
        initial={{ opacity: 0, y: 8, scale: 0.99 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={{ duration: 0.28, ease: [0.22, 1, 0.36, 1] }}
        className={`relative overflow-hidden rounded-[var(--radius-lg)] border bg-[var(--color-paper-raised)] shadow-[var(--shadow-subtle)] ${
          isHighlighted
            ? 'border-[var(--color-accent)] ring-2 ring-[var(--color-accent)]/35'
            : 'border-[var(--color-border-strong)]'
        }`}
      >
        {/* Distinctive mode header band */}
        <div
          className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5"
          style={{ backgroundColor: theme.headerBg, color: theme.headerInk }}
        >
          <div className="flex items-center gap-2.5">
            <TransitEmblem mode={transport.mode} size={32} />
            <div>
              <p className="text-[0.8125rem] font-semibold leading-tight">{theme.badge}</p>
              <p className="text-[0.72rem] opacity-85 leading-tight">{transport.label}</p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {savesNight && transport.mode === 'bus' && !isUnavailable && (
              <span className="inline-flex items-center gap-1 rounded-[var(--radius-sm)] bg-[var(--color-ink)] px-2 py-0.5 text-[0.6875rem] font-medium text-[var(--color-canvas)]">
                <Sparkles className="h-3 w-3 text-[var(--color-accent)]" aria-hidden="true" />
                Saves 1 stay night
              </span>
            )}
            <PriceSourceBadge
              provenance={transport.provenance}
              confidence={transport.confidence}
              available={transport.available}
              source={transport.source}
              retrievedAt={transport.retrievedAt}
              inverted
              compact
            />
          </div>
        </div>

        {/* Main Ticket Grid + Stub Split */}
        <div className="grid md:grid-cols-[1fr_188px]">
          {/* Left primary glanceable route area */}
          <div className="p-4 sm:p-5 space-y-4">
            <div className="flex items-center justify-between gap-3">
              <div>
                <p className="font-meta text-[1.75rem] sm:text-[2.1rem] font-medium leading-none tracking-tight text-[var(--color-ink)]">
                  {originCode}
                </p>
                <p className="mt-1 text-[0.75rem] text-[var(--color-ink-secondary)]">
                  {transport.originHub}
                </p>
              </div>

              <div className="flex flex-1 flex-col items-center px-2">
                <span className="font-meta text-[0.7rem] text-[var(--color-ink-secondary)] mb-1">
                  {transport.duration}
                </span>
                <div className="relative flex w-full items-center">
                  <span className="h-2 w-2 rounded-full border border-[var(--color-ink)] bg-[var(--color-canvas)] shrink-0" />
                  <span
                    className={`h-0 flex-1 ${
                      transport.mode === 'flight'
                        ? 'border-t-2 border-dotted border-[var(--color-ink)]/50'
                        : transport.mode === 'train'
                          ? 'border-t-2 border-solid border-[var(--color-forest)]'
                          : transport.mode === 'bus'
                            ? 'border-t-2 border-dashed border-[var(--color-accent)]'
                            : 'border-t-[3px] border-double border-[var(--color-border-strong)]'
                    }`}
                  />
                  <ArrowRight className="h-3.5 w-3.5 shrink-0 text-[var(--color-ink)]" aria-hidden="true" />
                </div>
                <span className="mt-1 font-meta text-[0.6875rem] text-[var(--color-muted)]">
                  {transport.departure} to {transport.arrival}
                </span>
              </div>

              <div className="text-right">
                <p className="font-meta text-[1.75rem] sm:text-[2.1rem] font-medium leading-none tracking-tight text-[var(--color-ink)]">
                  {destCode}
                </p>
                <p className="mt-1 text-[0.75rem] text-[var(--color-ink-secondary)]">
                  {transport.destinationHub}
                </p>
              </div>
            </div>

            {/* Structured Flighty/Wallet label-above-value grid */}
            <div className="grid grid-cols-3 gap-3 border-t border-[var(--color-border)] pt-3">
              <div>
                <p className="text-[0.6875rem] text-[var(--color-muted)]">{theme.refLabel}</p>
                <p className="mt-0.5 font-meta text-[0.8125rem] font-medium text-[var(--color-ink)]">
                  {theme.refVal}
                </p>
              </div>
              <div>
                <p className="text-[0.6875rem] text-[var(--color-muted)]">{theme.slotLabel}</p>
                <p className="mt-0.5 font-meta text-[0.8125rem] font-medium text-[var(--color-ink)]">
                  {theme.slotVal}
                </p>
              </div>
              <div>
                <p className="text-[0.6875rem] text-[var(--color-muted)]">{theme.seatLabel}</p>
                <p className="mt-0.5 font-meta text-[0.8125rem] font-medium text-[var(--color-ink)]">
                  {theme.seatVal}
                </p>
              </div>
            </div>
          </div>

          {/* Right tear-off stub with physical notches */}
          <div className="relative flex flex-col justify-between gap-3 border-t border-dashed border-[var(--color-border-strong)] bg-[var(--color-surface)]/55 p-4 md:border-l md:border-t-0">
            {/* Semicircle physical ticket cutouts */}
            <span
              aria-hidden="true"
              className="hidden md:block absolute -left-[9px] -top-[9px] h-[18px] w-[18px] rounded-full border"
              style={notchStyle}
            />
            <span
              aria-hidden="true"
              className="hidden md:block absolute -left-[9px] -bottom-[9px] h-[18px] w-[18px] rounded-full border"
              style={notchStyle}
            />

            <div className="flex items-start justify-between gap-2 md:flex-col">
              <div>
                <p className="text-[0.6875rem] text-[var(--color-muted)]">Round-trip / person</p>
                <p className="font-meta text-[1.25rem] font-semibold leading-tight text-[var(--color-ink)]">
                  {isUnavailable ? 'Unavailable' : formatINR(transport.costPerPersonRoundTrip)}
                </p>
                {!isUnavailable ? (
                  <p className="font-meta text-[0.7rem] text-[var(--color-ink-secondary)]">
                    {formatINR(transport.oneWayCost)} each way
                  </p>
                ) : (
                  transport.unavailableReason && (
                    <p className="mt-0.5 text-[0.7rem] text-[var(--color-warning)]">
                      {transport.unavailableReason}
                    </p>
                  )
                )}
              </div>

              {transport.mode === 'train' ? (
                <SampleQrMatrix seed={transport.id} />
              ) : transport.mode === 'flight' ? (
                <SampleBarcode seed={transport.id} />
              ) : (
                <span className="rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-canvas)] px-2 py-1 font-meta text-[0.6875rem] text-[var(--color-ink-secondary)]">
                  {theme.tag}
                </span>
              )}
            </div>

            <div className="space-y-1.5">
              <p className="text-[0.7rem] text-[var(--color-ink-secondary)] leading-snug">
                {transport.provenance?.disclaimer || transport.operatorNote}
              </p>
              {transport.bookingUrl && (
                <a
                  href={transport.bookingUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 text-[0.72rem] font-medium text-[var(--color-ink)] underline underline-offset-2 hover:text-[var(--color-forest-text)]"
                >
                  Check live fare
                  <ExternalLink className="h-3 w-3" aria-hidden="true" />
                </a>
              )}
            </div>
          </div>
        </div>
      </motion.div>
    </div>
  );
}
