import type { TransportMode } from '../types/trip';

/**
 * Tasteful layered dimensional vector emblems (subtle soft depth, dual planes,
 * matched strictly to Safar's palette so dense transit views scan in a glance).
 */
export function TransitEmblem({ mode, size = 40 }: { mode: TransportMode; size?: number }) {
  if (mode === 'flight') {
    return (
      <svg width={size} height={size} viewBox="0 0 48 48" fill="none" aria-hidden="true">
        <rect x="3" y="3" width="42" height="42" rx="12" fill="var(--color-ink)" />
        <rect x="3" y="3" width="42" height="42" rx="12" fill="url(#emblem-flight-sheen)" />
        {/* Soft drop plane shadow */}
        <path
          d="M12 27.5L22.5 23L27 13L30.5 13.5L27.5 23.5L36 22L38 19L40.5 19.5L38.8 24.5L40.5 29.5L38 30L36 27L27.5 25.5L30.5 35.5L27 36L22.5 26L12 28.5Z"
          fill="var(--color-ink)"
          opacity="0.35"
          transform="translate(0 2.5)"
        />
        {/* Crisp tilted 3D aircraft body */}
        <path
          d="M11 26L21.5 22L26 11.5L29.6 12L26.8 22.2L35.5 20.6L37.6 17.5L40 18L38.4 23.2L40 28.4L37.6 28.9L35.5 25.8L26.8 24.2L29.6 34.4L26 34.9L21.5 24.4L11 27.2Z"
          fill="var(--color-canvas)"
        />
        <path d="M26 11.5L29.6 12L26.8 22.2L21.5 22Z" fill="var(--color-sand)" />
        <circle cx="34.5" cy="23.2" r="1.4" fill="var(--color-accent)" />
        <defs>
          <linearGradient id="emblem-flight-sheen" x1="6" y1="4" x2="42" y2="44" gradientUnits="userSpaceOnUse">
            <stop stopColor="var(--color-paper-raised)" stopOpacity="0.16" />
            <stop offset="1" stopColor="var(--color-ink)" stopOpacity="0.2" />
          </linearGradient>
        </defs>
      </svg>
    );
  }

  if (mode === 'train') {
    return (
      <svg width={size} height={size} viewBox="0 0 48 48" fill="none" aria-hidden="true">
        <rect x="3" y="3" width="42" height="42" rx="12" fill="var(--color-forest)" />
        <rect x="3" y="3" width="42" height="42" rx="12" fill="url(#emblem-train-sheen)" />
        {/* Track perspective */}
        <path d="M14 39L19 32M34 39L29 32" stroke="var(--color-sand)" strokeWidth="2.2" strokeLinecap="round" opacity="0.7" />
        <line x1="15.5" y1="36.5" x2="32.5" y2="36.5" stroke="var(--color-sand)" strokeWidth="1.8" strokeLinecap="round" opacity="0.6" />
        {/* Train front layered body */}
        <rect x="14" y="10" width="20" height="23" rx="6" fill="var(--color-canvas)" />
        <rect x="14" y="21" width="20" height="12" rx="5" fill="var(--color-sand)" />
        <rect x="17" y="13.5" width="14" height="8" rx="2.5" fill="var(--color-ink)" opacity="0.88" />
        {/* Windshield highlight */}
        <path d="M18.5 14.5H25L20 20.5H18.5Z" fill="var(--color-canvas)" opacity="0.22" />
        {/* Headlights */}
        <circle cx="19" cy="28" r="2" fill="var(--color-accent)" />
        <circle cx="29" cy="28" r="2" fill="var(--color-accent)" />
        {/* Top pantograph bar */}
        <path d="M19.5 10L24 7L28.5 10" stroke="var(--color-sand)" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
        <defs>
          <linearGradient id="emblem-train-sheen" x1="8" y1="4" x2="40" y2="44" gradientUnits="userSpaceOnUse">
            <stop stopColor="var(--color-paper-raised)" stopOpacity="0.18" />
            <stop offset="1" stopColor="var(--color-ink)" stopOpacity="0.18" />
          </linearGradient>
        </defs>
      </svg>
    );
  }

  if (mode === 'bus') {
    return (
      <svg width={size} height={size} viewBox="0 0 48 48" fill="none" aria-hidden="true">
        <rect x="3" y="3" width="42" height="42" rx="12" fill="var(--color-accent)" />
        <rect x="3" y="3" width="42" height="42" rx="12" fill="url(#emblem-bus-sheen)" />
        {/* Ground shadow */}
        <ellipse cx="24" cy="36.5" rx="14" ry="2.2" fill="var(--color-ink)" opacity="0.22" />
        {/* Volvo coach side-3/4 silhouette */}
        <rect x="9" y="13" width="30" height="20" rx="5" fill="var(--color-canvas)" />
        <path d="M9 27H39V28C39 30.8 36.8 33 34 33H14C11.2 33 9 30.8 9 28V27Z" fill="var(--color-sand)" />
        {/* Tinted panoramic windows */}
        <rect x="12" y="16" width="11" height="8" rx="1.8" fill="var(--color-ink)" opacity="0.86" />
        <rect x="25" y="16" width="11" height="8" rx="1.8" fill="var(--color-ink)" opacity="0.86" />
        <path d="M13 17H19L15 23H13Z" fill="var(--color-canvas)" opacity="0.2" />
        {/* Stripe & wheels */}
        <rect x="12" y="26.5" width="24" height="2" rx="1" fill="var(--color-ink)" opacity="0.18" />
        <circle cx="16.5" cy="33.5" r="3.6" fill="var(--color-ink)" />
        <circle cx="16.5" cy="33.5" r="1.4" fill="var(--color-sand)" />
        <circle cx="31.5" cy="33.5" r="3.6" fill="var(--color-ink)" />
        <circle cx="31.5" cy="33.5" r="1.4" fill="var(--color-sand)" />
        <defs>
          <linearGradient id="emblem-bus-sheen" x1="8" y1="4" x2="40" y2="44" gradientUnits="userSpaceOnUse">
            <stop stopColor="var(--color-paper-raised)" stopOpacity="0.22" />
            <stop offset="1" stopColor="var(--color-ink)" stopOpacity="0.12" />
          </linearGradient>
        </defs>
      </svg>
    );
  }

  // cab
  return (
    <svg width={size} height={size} viewBox="0 0 48 48" fill="none" aria-hidden="true">
      <rect x="3" y="3" width="42" height="42" rx="12" fill="var(--color-sand)" />
      <rect x="3" y="3" width="42" height="42" rx="12" stroke="var(--color-border-strong)" strokeWidth="1" />
      <ellipse cx="24" cy="35.5" rx="15" ry="2.2" fill="var(--color-ink)" opacity="0.16" />
      {/* SUV cabin */}
      <path d="M13 23L16.5 14.5C17.2 13 18.6 12 20.3 12H27.7C29.4 12 30.8 13 31.5 14.5L35 23H13Z" fill="var(--color-ink)" />
      <path d="M16 21.5L18.4 15.6C18.8 14.7 19.6 14.2 20.6 14.2H27.4C28.4 14.2 29.2 14.7 29.6 15.6L32 21.5H16Z" fill="var(--color-paper-raised)" opacity="0.88" />
      {/* Lower body */}
      <rect x="8.5" y="21.5" width="31" height="10.5" rx="4.5" fill="var(--color-ink)" />
      <rect x="10.5" y="25.2" width="5" height="2.4" rx="1.2" fill="var(--color-accent)" />
      <rect x="32.5" y="25.2" width="5" height="2.4" rx="1.2" fill="var(--color-accent)" />
      {/* Wheels */}
      <circle cx="15.5" cy="32.5" r="3.8" fill="var(--color-paper-raised)" stroke="var(--color-ink)" strokeWidth="2.2" />
      <circle cx="32.5" cy="32.5" r="3.8" fill="var(--color-paper-raised)" stroke="var(--color-ink)" strokeWidth="2.2" />
    </svg>
  );
}

/**
 * Tactile 3D-layered single traveller figurine used in dynamic group composition.
 */
export function TravellerFigure({
  index,
  tone,
}: {
  index: number;
  tone: 'ink' | 'forest' | 'accent' | 'sand';
}) {
  const palette = {
    ink: { body: 'var(--color-ink)', head: '#E3B995', pack: 'var(--color-accent)' },
    forest: { body: 'var(--color-forest)', head: '#C99672', pack: 'var(--color-ink)' },
    accent: { body: 'var(--color-accent)', head: '#D8A985', pack: 'var(--color-ink)' },
    sand: { body: '#6D707B', head: '#EBC8A9', pack: 'var(--color-forest)' },
  }[tone];

  return (
    <svg
      width="32"
      height="38"
      viewBox="0 0 32 38"
      fill="none"
      aria-label={`Traveller ${index + 1}`}
      className="shrink-0"
    >
      {/* Subtle ground shadow */}
      <ellipse cx="16" cy="35" rx="9" ry="2" fill="var(--color-ink)" opacity="0.14" />
      {/* Backpack depth */}
      <rect x="5" y="16" width="8" height="12" rx="3" fill={palette.pack} />
      {/* Shoulders / coat */}
      <path
        d="M8.5 28C8.5 21 11.4 17 16 17C20.6 17 23.5 21 23.5 28V31C23.5 32.1 22.6 33 21.5 33H10.5C9.4 33 8.5 32.1 8.5 31V28Z"
        fill={palette.body}
      />
      {/* Highlight plane for subtle depth */}
      <path
        d="M16 17C19.8 17 22.4 20.4 22.5 26V31C22.5 31.8 22 32.5 21.2 32.8H16V17Z"
        fill="var(--color-paper-raised)"
        opacity="0.1"
      />
      {/* Head */}
      <circle cx="16" cy="10.2" r="5.6" fill={palette.head} />
      {/* Hair cap */}
      <path d="M10.6 9.6C10.9 6.3 13.1 4.4 16 4.4C18.9 4.4 21.1 6.3 21.4 9.6C19.8 8.3 17.8 7.8 16 7.8C14.2 7.8 12.2 8.3 10.6 9.6Z" fill="var(--color-ink)" opacity="0.86" />
    </svg>
  );
}

/**
 * Dimensional sun & mountain cloud glyph for weather pops.
 */
export function WeatherGlyph({ cool = false }: { cool?: boolean }) {
  return (
    <svg width="36" height="30" viewBox="0 0 36 30" fill="none" aria-hidden="true">
      <circle cx="15" cy="12" r="7" fill={cool ? 'var(--color-accent)' : 'var(--color-accent)'} />
      <circle cx="13" cy="10" r="3" fill="var(--color-paper-raised)" opacity="0.32" />
      <path
        d="M14 25H27C29.8 25 32 22.8 32 20C32 17.4 30 15.3 27.5 15C26.7 12.1 24 10 20.8 10C17 10 13.9 13.1 13.9 16.9C13.9 17.1 13.9 17.3 13.9 17.5C11.7 18 10 20 10 22.4C10 23.9 11.8 25 14 25Z"
        fill="var(--color-paper-raised)"
        stroke="var(--color-border-strong)"
        strokeWidth="1"
      />
    </svg>
  );
}
