import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { motion } from 'motion/react';
import type { CompanionState } from '../types/trip';

interface VoiceCompanionProps {
  state: CompanionState;
  size: 'hero' | 'compact';
  amplitude?: number;
  targetPoint?: { x: number; y: number } | null;
  onClick?: () => void;
  disabled?: boolean;
  ariaLabel?: string;
}

const STATE_META: Record<CompanionState, { label: string; tone: 'yellow' | 'green' | 'graphite' | 'error' }> = {
  idle: { label: 'Ready to listen', tone: 'yellow' },
  listening: { label: 'Listening', tone: 'yellow' },
  understanding: { label: 'Understanding', tone: 'graphite' },
  researching: { label: 'Researching', tone: 'green' },
  speaking: { label: 'Speaking', tone: 'yellow' },
  interrupted: { label: 'Paused', tone: 'graphite' },
  awaiting_confirmation: { label: 'Confirm', tone: 'yellow' },
  error_recovery: { label: 'Tap or type', tone: 'error' },
};

/**
 * Safar's fluid frosted-glass Voice Companion:
 * An optical glass lens housing delicate Sunshine Yellow (#FED415) acoustic
 * contours, specular glass reflections, and a Graphite (#272831) magnetic
 * pointer that smoothly tracks hovered cards and map pins.
 */
export function VoiceCompanion({
  state,
  size,
  amplitude = 0,
  targetPoint = null,
  onClick,
  disabled = false,
  ariaLabel,
}: VoiceCompanionProps) {
  const buttonRef = useRef<HTMLButtonElement | null>(null);
  const uid = useId().replace(/:/g, '');
  const coreFillId = `glass-core-fill-${uid}`;
  const specularId = `glass-specular-${uid}`;
  const [needleAngle, setNeedleAngle] = useState(28);
  const [waveTick, setWaveTick] = useState(0);

  useEffect(() => {
    if (targetPoint && buttonRef.current) {
      const rect = buttonRef.current.getBoundingClientRect();
      const cx = rect.left + rect.width / 2;
      const cy = rect.top + rect.height / 2;
      const deg = (Math.atan2(targetPoint.y - cy, targetPoint.x - cx) * 180) / Math.PI + 90;
      setNeedleAngle(deg);
      return;
    }

    if (state === 'idle') setNeedleAngle(28);
    else if (state === 'understanding') setNeedleAngle(0);
    else if (state === 'awaiting_confirmation') setNeedleAngle(42);
    else if (state === 'error_recovery') setNeedleAngle(-30);
  }, [targetPoint, state]);

  useEffect(() => {
    if (state !== 'listening' && state !== 'speaking' && state !== 'researching' && state !== 'idle') {
      return;
    }
    const id = window.setInterval(
      () => setWaveTick((t) => (t + 1) % 360),
      state === 'idle' ? 160 : 85
    );
    return () => window.clearInterval(id);
  }, [state]);

  const bars = useMemo(() => {
    const count = 20;
    const result: { angle: number; inner: number; outer: number }[] = [];
    for (let i = 0; i < count; i += 1) {
      const angle = (i * 360) / count;
      const phase = waveTick * 0.24 + i * 0.58;
      let length = 2.5;
      if (state === 'listening') {
        const organic = 0.5 + 0.5 * Math.sin(phase) * Math.cos(phase * 0.4 + i);
        const boost = amplitude > 0.02 ? amplitude * 13 : organic * 9.5;
        length = 4.5 + boost;
      } else if (state === 'speaking') {
        const cadence = 0.35 + 0.65 * Math.abs(Math.sin(phase * 1.15 + i * 0.22));
        length = 3.5 + cadence * 8.5;
      } else if (state === 'researching') {
        const sweep = (Math.sin((i / count) * Math.PI * 2 - waveTick * 0.16) + 1) / 2;
        length = 2 + sweep * 6;
      } else if (state === 'awaiting_confirmation') {
        length = i % 2 === 0 ? 5.5 : 2;
      }
      result.push({ angle, inner: 35, outer: 35 + length });
    }
    return result;
  }, [state, waveTick, amplitude]);

  const meta = STATE_META[state];
  const dim = size === 'hero' ? 156 : 50;
  const activeColor =
    meta.tone === 'yellow'
      ? 'var(--color-accent)'
      : meta.tone === 'green'
        ? 'var(--color-forest)'
        : meta.tone === 'error'
          ? 'var(--color-danger)'
          : 'var(--color-ink)';

  const fluidScale = state === 'listening' ? [1, 1.04, 0.99, 1] : state === 'speaking' ? [1, 1.03, 1] : 1;

  return (
    <motion.button
      ref={buttonRef}
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-label={ariaLabel ?? `Safar voice companion — ${meta.label}`}
      className="safar-lens-glass relative inline-flex items-center justify-center rounded-full border border-[var(--glass-border)] focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[var(--color-ink)]"
      style={{ width: dim, height: dim }}
      animate={{ scale: fluidScale }}
      transition={{
        duration: state === 'listening' ? 1.8 : 0.9,
        repeat: state === 'listening' || state === 'speaking' ? Infinity : 0,
        ease: 'easeInOut',
      }}
      whileTap={{ scale: 0.95 }}
    >
      <svg viewBox="0 0 120 120" className="h-full w-full overflow-visible" aria-hidden="true">
        <defs>
          <radialGradient id={coreFillId} cx="35%" cy="28%" r="72%">
            <stop offset="0%" stopColor="var(--color-canvas)" stopOpacity="0.96" />
            <stop offset="68%" stopColor="var(--color-surface)" stopOpacity="0.72" />
            <stop offset="100%" stopColor="var(--color-border)" stopOpacity="0.6" />
          </radialGradient>
          <linearGradient id={specularId} x1="20%" y1="5%" x2="80%" y2="85%">
            <stop offset="0%" stopColor="var(--color-canvas)" stopOpacity="0.95" />
            <stop offset="42%" stopColor="var(--color-canvas)" stopOpacity="0.18" />
            <stop offset="100%" stopColor="var(--color-canvas)" stopOpacity="0" />
          </linearGradient>
        </defs>

        {/* Subtle translucent yellow ambient refraction ring */}
        <motion.circle
          cx="60"
          cy="60"
          r="50"
          fill="none"
          stroke={state === 'error_recovery' ? 'var(--color-danger)' : activeColor}
          strokeWidth={size === 'hero' ? (state === 'idle' ? '1.6' : '2.4') : '2.8'}
          strokeDasharray={state === 'error_recovery' ? '10 8' : state === 'researching' ? '82 232' : '210 105'}
          strokeLinecap="round"
          opacity={state === 'idle' ? 0.55 : 0.95}
          animate={{ rotate: state === 'researching' ? 360 : state === 'listening' ? -360 : 360 }}
          transition={{
            duration: state === 'researching' ? 2.6 : state === 'listening' ? 6 : 22,
            repeat: Infinity,
            ease: 'linear',
          }}
          style={{ transformOrigin: '60px 60px' }}
        />

        {/* Inner fluid frosted membrane */}
        <motion.path
          d="M60 19 C82 19, 100 36, 101 59 C101 82, 83 101, 59 101 C37 101, 19 82, 19 60 C19 37, 38 19, 60 19 Z"
          fill={`url(#${coreFillId})`}
          stroke="var(--color-border-strong)"
          strokeWidth={size === 'hero' ? '1' : '1.4'}
          animate={{
            rotate: state === 'understanding' ? 90 : waveTick * 0.2,
          }}
          transition={{ duration: 0.5, ease: 'easeOut' }}
          style={{ transformOrigin: '60px 60px' }}
        />

        {/* Specular upper glass reflection crescent */}
        <path
          d="M27 45 C32 28, 49 20, 69 22 C79 23, 86 28, 91 35 C78 27, 56 26, 40 36 C33 40, 29 44, 27 45 Z"
          fill={`url(#${specularId})`}
        />

        {/* Voice-reactive acoustic ticks */}
        {(state !== 'idle' || size === 'hero') && (
          <g>
            {bars.map((bar, idx) => (
              <line
                key={idx}
                x1={60 + Math.cos(((bar.angle - 90) * Math.PI) / 180) * bar.inner}
                y1={60 + Math.sin(((bar.angle - 90) * Math.PI) / 180) * bar.inner}
                x2={60 + Math.cos(((bar.angle - 90) * Math.PI) / 180) * bar.outer}
                y2={60 + Math.sin(((bar.angle - 90) * Math.PI) / 180) * bar.outer}
                stroke={
                  state === 'idle'
                    ? 'var(--color-border-strong)'
                    : idx % 2 === 0
                      ? activeColor
                      : 'var(--color-ink)'
                }
                strokeWidth={size === 'hero' ? '1.9' : '2.6'}
                strokeLinecap="round"
                opacity={state === 'idle' ? 0.6 : state === 'interrupted' ? 0.45 : 0.92}
              />
            ))}
          </g>
        )}

        {/* Inner Sunshine Yellow glass disc */}
        <motion.circle
          cx="60"
          cy="60"
          r="24"
          fill={
            state === 'researching'
              ? 'var(--color-forest-soft)'
              : state === 'error_recovery'
                ? 'var(--color-danger-soft)'
                : state === 'listening' || state === 'speaking'
                  ? 'var(--color-accent)'
                  : 'var(--color-accent-soft)'
          }
          stroke={state === 'listening' ? 'var(--color-ink)' : activeColor}
          strokeWidth={size === 'hero' ? '1.2' : '1.8'}
          animate={{
            scale: state === 'speaking' ? [1, 1.07, 1] : state === 'interrupted' ? [1, 0.93, 1] : 1,
          }}
          transition={{
            duration: state === 'speaking' ? 0.85 : 0.3,
            repeat: state === 'speaking' ? Infinity : 0,
            ease: 'easeInOut',
          }}
          style={{ transformOrigin: '60px 60px' }}
        />

        {/* Subtle glossy highlight inside center disc */}
        <ellipse cx="54" cy="49" rx="9" ry="4.5" fill="var(--color-canvas)" opacity="0.58" transform="rotate(-18 54 49)" />

        {/* Magnetic compass jewel pointer */}
        <motion.g
          animate={{
            rotate: state === 'researching' ? [needleAngle, needleAngle + 360] : needleAngle,
          }}
          transition={
            state === 'researching'
              ? { duration: 4, repeat: Infinity, ease: 'linear' }
              : { type: 'spring', stiffness: 200, damping: 20 }
          }
          style={{ transformOrigin: '60px 60px' }}
        >
          <path
            d="M60 41 L65.5 60 L60 56.8 L54.5 60 Z"
            fill={state === 'researching' ? 'var(--color-forest-text)' : 'var(--color-ink)'}
          />
          <path
            d="M60 79 L64 60 L60 63.2 L56 60 Z"
            fill={state === 'listening' || state === 'speaking' ? 'var(--color-canvas)' : 'var(--color-accent)'}
            stroke="var(--color-ink)"
            strokeWidth="0.8"
          />
          <circle cx="60" cy="60" r="2.8" fill="var(--color-canvas)" stroke="var(--color-ink)" strokeWidth="1.4" />
        </motion.g>
      </svg>
    </motion.button>
  );
}
