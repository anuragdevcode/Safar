import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import test from 'node:test';

const uiRoot = resolve(process.cwd());
const read = (rel: string) => readFileSync(resolve(uiRoot, rel), 'utf-8');

test('global.css defines sunlit skeleton shimmer and static reduced-motion fallback', () => {
  const css = read('src/styles/global.css');
  assert.match(css, /@keyframes safar-sun-shimmer/);
  assert.match(css, /\.safar-skeleton\b/);
  assert.match(css, /\.safar-skeleton-sun\b/);
  assert.match(css, /\.safar-skeleton-map\b/);
  assert.match(css, /\.safar-thinking-dot\b/);
  const reducedIdx = css.indexOf('prefers-reduced-motion: reduce');
  assert.ok(reducedIdx >= 0, 'Expected prefers-reduced-motion block');
  const reducedBlock = css.slice(reducedIdx);
  assert.match(reducedBlock, /\.safar-skeleton/);
  assert.match(reducedBlock, /animation:\s*none\s*!important/);
});

test('Skeleton.tsx exports all domain-matched presets with aria-busy and aria-live', () => {
  const src = read('src/components/Skeleton.tsx');
  for (const name of [
    'useDelayedLoading',
    'SkeletonBlock',
    'SkeletonText',
    'ThinkingDots',
    'ResearchStepShimmer',
    'TransitTicketSkeleton',
    'TicketsViewSkeleton',
    'StaysViewSkeleton',
    'ExperienceCardsSkeleton',
    'BookingPreviewSkeleton',
    'ItineraryViewSkeleton',
    'JournalViewSkeleton',
    'MapSkeleton',
    'CoworkBriefSkeleton',
    'DocumentImportSkeleton',
    'PhotoMatchBannerSkeleton',
  ]) {
    assert.match(src, new RegExp(`export (?:function|const) ${name}\\b`), `Missing ${name}`);
  }
  assert.match(src, /aria-busy="true"/);
  assert.match(src, /aria-live="polite"/);
});

test('views and boundaries use shape-matched skeletons and ResearchStrip handles interrupted', () => {
  const app = read('src/App.tsx');
  assert.doesNotMatch(app, /ViewChunkFallback/);
  for (const preset of [
    'TicketsViewSkeleton',
    'StaysViewSkeleton',
    'JournalViewSkeleton',
    'ItineraryViewSkeleton',
    'MapSkeleton',
    'TransitTicketSkeleton',
    'ExperienceCardsSkeleton',
    'PhotoMatchBannerSkeleton',
  ]) {
    assert.ok(app.includes(preset), `App.tsx should render ${preset}`);
  }

  const boundary = read('src/components/AsyncStateBoundary.tsx');
  assert.match(boundary, /aria-busy=/);
  assert.match(boundary, /useDelayedLoading/);

  const strip = read('src/components/ResearchStrip.tsx');
  assert.match(strip, /step\.status === 'interrupted'/);
  assert.match(strip, /ResearchStepShimmer/);
  assert.match(strip, /aria-busy=\{isResearching\}/);
});
