interface SafarLogoProps {
  compact?: boolean;
  tagline?: boolean;
  size?: 'sm' | 'md' | 'lg' | 'xl';
  className?: string;
}

const SIZE_MAP = {
  sm: { word: 'text-[1.12rem]', mark: 'h-[0.75em] w-[0.72em]', tag: 'text-[0.6875rem]', mono: 26 },
  md: { word: 'text-[1.42rem]', mark: 'h-[0.74em] w-[0.72em]', tag: 'text-[0.75rem]', mono: 30 },
  lg: { word: 'text-[2.1rem]', mark: 'h-[0.74em] w-[0.72em]', tag: 'text-[0.875rem]', mono: 40 },
  xl: { word: 'text-[3.1rem]', mark: 'h-[0.74em] w-[0.72em]', tag: 'text-[0.95rem]', mono: 52 },
};

/**
 * Custom Safar brand wordmark — Bodoni Moda Didone serif paired with our signature
 * barless peak chevron (Λ) replacing the second A's crossbar, inspired by mountain
 * ridges, route waypoints, and forward motion.
 */
export function SafarLogo({
  compact = false,
  tagline = false,
  size = 'md',
  className = '',
}: SafarLogoProps) {
  const s = SIZE_MAP[size];

  if (compact) {
    return (
      <span
        className={`inline-flex shrink-0 items-center justify-center rounded-full border border-[var(--color-ink)] bg-[var(--color-accent)] text-[var(--color-ink)] select-none ${className}`}
        style={{ width: s.mono, height: s.mono }}
        aria-label="Safar"
      >
        <svg viewBox="0 0 32 32" className="h-[68%] w-[68%]" fill="none" aria-hidden="true">
          <path
            d="M7 25L16 6.5L25 25"
            stroke="currentColor"
            strokeWidth="2.8"
            strokeLinecap="square"
            strokeLinejoin="miter"
          />
          <circle cx="16" cy="25" r="2" fill="currentColor" />
        </svg>
      </span>
    );
  }

  return (
    <span className={`inline-flex flex-col items-center select-none leading-none ${className}`}>
      <span
        role="img"
        aria-label="SAFAR"
        className={`font-brand-serif inline-flex items-baseline leading-none text-current ${s.word}`}
        style={{ letterSpacing: '0.03em' }}
      >
        <span aria-hidden="true">SAF</span>
        {/* Signature barless Didone peak Λ optically matched to Bodoni Moda capitals */}
        <svg
          viewBox="0 0 42 40"
          className={`inline-block shrink-0 ${s.mark}`}
          style={{
            marginLeft: '0.015em',
            marginRight: '0.025em',
            transform: 'translateY(-0.018em)',
          }}
          fill="currentColor"
          aria-hidden="true"
        >
          {/* Thin hairline left diagonal leg */}
          <polygon points="21,1.5 22.8,1.5 6.8,39.2 4.1,39.2" />
          {/* Bold high-contrast Didone right stem */}
          <polygon points="20.4,1.5 24.4,1.5 37.9,39.2 31.8,39.2" />
          {/* Razor Didone hairline foot serifs */}
          <rect x="0.8" y="38.2" width="10.2" height="1.4" />
          <rect x="28.6" y="38.2" width="12.6" height="1.4" />
        </svg>
        <span aria-hidden="true">R</span>
      </span>

      {tagline && (
        <span
          className={`mt-1.5 font-medium tracking-[-0.01em] opacity-85 ${s.tag}`}
          style={{ fontFamily: 'var(--font-sans)' }}
        >
          Travel that plans itself
        </span>
      )}
    </span>
  );
}
