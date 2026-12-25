import { motion } from 'motion/react';
import { ArrowRight, Compass } from 'lucide-react';
import type { DestinationProfile } from '../types/trip';
import { formatINR } from '../services/budget';
import { SafeImage } from './PriceSourceBadge';

interface DestinationCompareProps {
  destinations: DestinationProfile[];
  budgetPerPerson: number;
  origin: string;
  month?: string;
  activeId: string | null;
  onHover: (id: string | null) => void;
  onChoose: (id: string) => void;
}

export function DestinationCompare({
  destinations,
  budgetPerPerson,
  origin,
  month = 'February',
  activeId,
  onHover,
  onChoose,
}: DestinationCompareProps) {
  const isDelhiOrigin = /^(new )?delhi$/i.test(origin.trim());
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-[var(--color-border)] pb-3">
        <div>
          <p className="font-eyebrow text-[var(--color-muted)]">OPEN DISCOVERY / {origin}</p>
          <h2 className="font-editorial mt-1 text-[2.3rem] leading-[0.98] text-[var(--color-ink)]">
            Options around {formatINR(budgetPerPerson)}
          </h2>
          <p className="mt-1 text-[0.875rem] text-[var(--color-ink-secondary)]">
            Matched from {origin} using live quotes where available and planning estimates. Hover to inspect on the map.
          </p>
        </div>
        <span className="font-eyebrow text-[var(--color-muted)]">
          {String(destinations.length).padStart(2, '0')} candidates
        </span>
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        {destinations.map((dest) => {
          const isWithin = dest.typicalWeekendBudget <= budgetPerPerson + 200;
          const isActive = activeId === dest.id;
          const weather =
            dest.weather?.[month] ??
            dest.weather?.default ??
            Object.values(dest.weather ?? {})[0] ??
            null;
          const distanceKm =
            dest.distanceFromOriginKm ?? (isDelhiOrigin ? dest.distanceFromDelhiKm : undefined);
          return (
            <motion.article
              key={dest.id}
              onMouseEnter={() => onHover(dest.id)}
              onMouseLeave={() => onHover(null)}
              whileHover={{ y: -2 }}
              transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
              className={`group flex flex-col overflow-hidden rounded-[var(--radius-lg)] border bg-[var(--color-paper-raised)] transition-colors ${
                isActive ? 'border-[var(--color-ink)]' : 'border-[var(--color-border)]'
              }`}
            >
              <motion.div
                layoutId={`dest-hero-${dest.id}`}
                transition={{ duration: 0.42, ease: [0.22, 1, 0.36, 1] }}
                className="relative aspect-[16/10] w-full overflow-hidden bg-[var(--color-surface)]"
              >
                <SafeImage
                  src={dest.heroImage}
                  alt={`${dest.name}, ${dest.region}`}
                  className="h-full w-full object-cover"
                />
              </motion.div>

              <div className="flex flex-1 flex-col p-4">
                <div className="flex items-baseline justify-between gap-2">
                  <h3 className="font-editorial text-[2rem] leading-none text-[var(--color-ink)]">
                    {dest.name}
                  </h3>
                  <span
                    className={`font-meta text-[0.75rem] font-medium ${
                      isWithin ? 'text-[var(--color-forest-text)]' : 'text-[var(--color-warning)]'
                    }`}
                  >
                    ~{formatINR(dest.typicalWeekendBudget)}
                  </span>
                </div>

                <p className="mt-1.5 font-eyebrow text-[0.625rem] text-[var(--color-muted)]">
                  {dest.region}
                  {distanceKm !== undefined ? ` · ${Math.round(distanceKm)} km` : ''}
                  {weather ? ` · ${weather.tempLow}°–${weather.tempHigh}°C` : ''}
                </p>

                <p className="mt-2.5 text-[0.875rem] text-[var(--color-ink-secondary)] leading-snug">
                  {dest.tagline}
                </p>

                <div className="mt-3 flex flex-wrap gap-1.5">
                  {dest.idealFor.slice(0, 3).map((tag) => (
                    <span
                      key={tag}
                      className="rounded-[var(--radius-sm)] bg-[var(--color-surface)] px-2 py-0.5 text-[0.75rem] text-[var(--color-ink-secondary)]"
                    >
                      {tag}
                    </span>
                  ))}
                </div>

                <div className="mt-auto pt-4 flex items-center justify-between border-t border-[var(--color-border)]/70 mt-4">
                  <span className="inline-flex items-center gap-1 font-meta text-[0.7rem] text-[var(--color-muted)]">
                    <Compass className="h-3 w-3" aria-hidden="true" />
                    {dest.defaultDays}d ideal
                  </span>
                  <button
                    type="button"
                    onClick={() => onChoose(dest.id)}
                    className="inline-flex items-center gap-1.5 rounded-[var(--radius-full)] bg-[var(--color-ink)] px-4 py-1.5 text-[0.75rem] font-medium uppercase tracking-[0.06em] text-[var(--color-paper-raised)] transition-colors hover:bg-[var(--color-accent)] hover:text-[var(--color-ink)]"
                  >
                    <span>Plan {dest.name}</span>
                    <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                </div>
              </div>
            </motion.article>
          );
        })}
      </div>
    </div>
  );
}
