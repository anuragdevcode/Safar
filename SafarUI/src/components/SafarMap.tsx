import { useEffect, useMemo, useRef, useState } from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import { Minus, Plus, Compass, Layers } from 'lucide-react';
import type { DestinationProfile, ExperienceItem, LatLng, StayOption, TransportOption } from '../types/trip';

interface MapPinItem {
  id: string;
  label: string;
  coords: LatLng;
  index?: number;
  active?: boolean;
  saved?: boolean;
  accent?: boolean;
  kind: 'destination' | 'experience' | 'stay' | 'origin';
}

interface SafarMapProps {
  destination: DestinationProfile | null;
  candidateDestinations: DestinationProfile[];
  experiences: ExperienceItem[];
  savedExperienceIds: string[];
  selectedExperienceIds: string[];
  activeTargetId: string | null;
  activeTransport: TransportOption | null;
  activeStay: StayOption | null;
  showRoute: boolean;
  changedIds?: string[];
  dayFilter?: number | 'all';
  availableDays?: number[];
  onChangeDayFilter?: (day: number | 'all') => void;
  showLegend?: boolean;
  onSelectDestination: (id: string) => void;
  onSelectExperience: (exp: ExperienceItem, screenPoint?: { x: number; y: number }) => void;
  onHoverTarget: (id: string | null, screenPoint?: { x: number; y: number }) => void;
  className?: string;
}

const INDIA_CENTER: [number, number] = [24.2, 77.6];

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

export function SafarMap({
  destination,
  candidateDestinations,
  experiences,
  savedExperienceIds,
  selectedExperienceIds,
  activeTargetId,
  activeTransport,
  activeStay,
  showRoute,
  changedIds = [],
  dayFilter = 'all',
  availableDays = [],
  onChangeDayFilter,
  showLegend = false,
  onSelectDestination,
  onSelectExperience,
  onHoverTarget,
  className = '',
}: SafarMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const markersLayerRef = useRef<L.LayerGroup | null>(null);
  const routeLayerRef = useRef<L.LayerGroup | null>(null);
  const [tilesFailed, setTilesFailed] = useState(false);
  const [mapZoomLabel, setMapZoomLabel] = useState('Regional');

  const [mapZoomLevel, setMapZoomLevel] = useState(5);

  const pins = useMemo<MapPinItem[]>(() => {
    if (!destination) {
      return candidateDestinations.map((d, idx) => ({
        id: d.id,
        label: d.name,
        coords: d.coords,
        index: idx + 1,
        active: activeTargetId === d.id,
        accent: activeTargetId === d.id,
        kind: 'destination',
      }));
    }

    // In regional/corridor view show clean origin + destination anchor instead of cramming local pins
    if (showRoute && mapZoomLevel <= 9 && activeTransport && activeTransport.routePoints.length > 0) {
      return [
        {
          id: 'origin-hub',
          label: activeTransport.originHub,
          coords: activeTransport.routePoints[0],
          kind: 'origin',
        },
        {
          id: destination.id,
          label: destination.name,
          coords: destination.coords,
          active: true,
          accent: changedIds.includes('transport'),
          kind: 'destination',
        },
      ];
    }

    const filteredExperiences =
      dayFilter === 'all' ? experiences : experiences.filter((e) => e.dayHint === dayFilter);

    const items: MapPinItem[] = filteredExperiences.map((exp, idx) => ({
      id: exp.id,
      label: exp.title.split(' ').slice(0, 2).join(' '),
      coords: exp.coords,
      index: idx + 1,
      active: activeTargetId === exp.id,
      saved: savedExperienceIds.includes(exp.id) || selectedExperienceIds.includes(exp.id),
      accent: changedIds.includes(exp.id),
      kind: 'experience',
    }));

    if (activeStay && (dayFilter === 'all' || dayFilter === 1)) {
      items.push({
        id: activeStay.id,
        label: 'Stay',
        coords: activeStay.coords,
        active: activeTargetId === activeStay.id,
        accent: changedIds.includes('stay'),
        kind: 'stay',
      });
    }

    return items;
  }, [
    destination,
    candidateDestinations,
    experiences,
    savedExperienceIds,
    selectedExperienceIds,
    activeTargetId,
    activeStay,
    activeTransport,
    showRoute,
    changedIds,
    mapZoomLevel,
    dayFilter,
  ]);

  // Initialize Leaflet map once
  const hasFittedOnceRef = useRef(false);

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;

    const map = L.map(containerRef.current, {
      center: INDIA_CENTER,
      zoom: 5,
      zoomControl: false,
      attributionControl: true,
      scrollWheelZoom: true,
    });

    const tileLayer = L.tileLayer(
      'https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}',
      {
        attribution: 'Tiles &copy; Esri &mdash; Esri, HERE, Garmin',
        maxZoom: 16,
      }
    );

    const labelLayer = L.tileLayer(
      'https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Reference/MapServer/tile/{z}/{y}/{x}',
      {
        maxZoom: 16,
        opacity: 0.72,
      }
    );

    let errCount = 0;
    tileLayer.on('tileerror', () => {
      errCount += 1;
      if (errCount >= 3) {
        setTilesFailed(true);
      }
    });
    tileLayer.on('tileload', () => {
      setTilesFailed(false);
    });

    tileLayer.addTo(map);
    labelLayer.addTo(map);
    routeLayerRef.current = L.layerGroup().addTo(map);
    markersLayerRef.current = L.layerGroup().addTo(map);

    map.on('zoomend', () => {
      const z = map.getZoom();
      setMapZoomLevel(z);
      setMapZoomLabel(z >= 12 ? 'Local' : z >= 8 ? 'Corridor' : 'Regional');
    });

    mapRef.current = map;

    const ro = new ResizeObserver(() => {
      try {
        map.invalidateSize({ animate: false });
      } catch {
        // ignore resize errors during unmount
      }
    });
    ro.observe(containerRef.current);

    return () => {
      ro.disconnect();
      map.remove();
      mapRef.current = null;
      hasFittedOnceRef.current = false;
    };
  }, []);

  // Update markers & routes cleanly whenever data changes
  useEffect(() => {
    const map = mapRef.current;
    const markersLayer = markersLayerRef.current;
    const routeLayer = routeLayerRef.current;
    if (!map || !markersLayer || !routeLayer) return;

    markersLayer.clearLayers();
    routeLayer.clearLayers();

    // Draw regional route polyline when research/itinerary is active
    if (destination && showRoute && activeTransport && activeTransport.routePoints.length > 1) {
      const latlngs = activeTransport.routePoints.map((p) => [p.lat, p.lng] as [number, number]);
      // Crisp graphite casing beneath Sunshine Yellow active route
      L.polyline(latlngs, {
        color: '#191814',
        weight: 5.5,
        opacity: 0.82,
        dashArray: activeTransport.mode === 'flight' ? '5 7' : undefined,
      }).addTo(routeLayer);

      L.polyline(latlngs, {
        color: '#FED415',
        weight: 3,
        opacity: 1,
        dashArray: activeTransport.mode === 'flight' ? '5 7' : undefined,
      }).addTo(routeLayer);
    }

    // Draw local loop linking selected experiences inside destination (filtered by day if active)
    if (destination && experiences.length > 1) {
      const selectedPts = experiences
        .filter(
          (e) =>
            selectedExperienceIds.includes(e.id) &&
            (dayFilter === 'all' || e.dayHint === dayFilter)
        )
        .sort((a, b) => a.dayHint - b.dayHint || a.slotHint.localeCompare(b.slotHint))
        .map((e) => [e.coords.lat, e.coords.lng] as [number, number]);
      if (selectedPts.length > 1) {
        L.polyline(selectedPts, {
          color: '#2E6642',
          weight: 2.5,
          opacity: 0.88,
          dashArray: '4 6',
        }).addTo(routeLayer);
      }
    }

    // Add interactive markers
    for (const pin of pins) {
      const badge = pin.index
        ? `<span class="safar-pin-dot">${pin.index}</span>`
        : pin.kind === 'stay'
          ? `<span class="safar-pin-dot">S</span>`
          : pin.kind === 'destination'
            ? `<span class="safar-pin-dot">D</span>`
            : `<span class="safar-pin-dot">A</span>`;

      const showLabel =
        pin.active ||
        pin.kind === 'origin' ||
        pin.kind === 'destination';

      const classes = [
        'safar-pin-button',
        pin.active ? 'is-active' : '',
        pin.saved ? 'is-saved' : '',
        pin.accent ? 'is-accent' : '',
        !showLabel ? 'is-compact' : '',
      ]
        .filter(Boolean)
        .join(' ');

      const labelHtml = showLabel ? `<span>${escapeHtml(pin.label)}</span>` : '';

      const icon = L.divIcon({
        className: 'safar-div-icon',
        html: `<button type="button" class="${classes}" title="${escapeHtml(pin.label)}" aria-label="${escapeHtml(pin.label)}">${badge}${labelHtml}</button>`,
        iconSize: [0, 0],
        iconAnchor: [12, 12],
      });

      const marker = L.marker([pin.coords.lat, pin.coords.lng], {
        icon,
        zIndexOffset: pin.active ? 1000 : pin.kind === 'stay' ? 400 : 100,
      });

      marker.on('click', () => {
        const pt = map.latLngToContainerPoint([pin.coords.lat, pin.coords.lng]);
        const rect = containerRef.current?.getBoundingClientRect();
        const screen = rect ? { x: rect.left + pt.x, y: rect.top + pt.y } : undefined;
        if (pin.kind === 'destination') {
          onSelectDestination(pin.id);
        } else if (pin.kind === 'experience') {
          const found = experiences.find((e) => e.id === pin.id);
          if (found) onSelectExperience(found, screen);
        }
      });

      marker.on('mouseover', () => {
        const pt = map.latLngToContainerPoint([pin.coords.lat, pin.coords.lng]);
        const rect = containerRef.current?.getBoundingClientRect();
        const screen = rect ? { x: rect.left + pt.x, y: rect.top + pt.y } : undefined;
        onHoverTarget(pin.id, screen);
      });

      marker.on('mouseout', () => {
        onHoverTarget(null);
      });

      marker.addTo(markersLayer);
    }
  }, [
    pins,
    destination,
    experiences,
    selectedExperienceIds,
    activeTransport,
    showRoute,
    onSelectDestination,
    onSelectExperience,
    onHoverTarget,
    dayFilter,
  ]);

  // Smooth context-aware camera transitions with container size & NaN guards
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    const rafId = window.requestAnimationFrame(() => {
      try {
        map.invalidateSize({ animate: false });
        const size = map.getSize();
        if (!size || size.x < 40 || size.y < 40) {
          return;
        }

        const safeFit = (pts: [number, number][], maxZoom: number) => {
          const valid = pts.filter(([lat, lng]) => Number.isFinite(lat) && Number.isFinite(lng));
          if (valid.length === 0) return;
          if (valid.length === 1) {
            if (hasFittedOnceRef.current) {
              map.flyTo(valid[0], Math.min(maxZoom, 12), { duration: 0.75 });
            } else {
              map.setView(valid[0], Math.min(maxZoom, 12), { animate: false });
            }
            hasFittedOnceRef.current = true;
            return;
          }
          const bounds = L.latLngBounds(valid).pad(0.24);
          const center = bounds.getCenter();
          if (!bounds.isValid() || !Number.isFinite(center.lat) || !Number.isFinite(center.lng)) {
            return;
          }
          if (hasFittedOnceRef.current) {
            map.fitBounds(bounds, {
              maxZoom,
              animate: true,
              duration: 0.75,
              paddingTopLeft: [40, showLegend ? 96 : 48],
              paddingBottomRight: [92, 48],
            });
          } else {
            map.fitBounds(bounds, {
              maxZoom,
              animate: false,
              paddingTopLeft: [40, showLegend ? 96 : 48],
              paddingBottomRight: [92, 48],
            });
          }
          hasFittedOnceRef.current = true;
        };

        if (!destination) {
          if (candidateDestinations.length > 0) {
            const pts: [number, number][] = candidateDestinations.map((d) => [d.coords.lat, d.coords.lng]);
            safeFit(pts, candidateDestinations.length === 1 ? 8 : 6);
          } else {
            map.setView(INDIA_CENTER, 4, { animate: hasFittedOnceRef.current });
            hasFittedOnceRef.current = true;
          }
          return;
        }

        if (showRoute && activeTransport && activeTransport.routePoints.length > 1) {
          safeFit(
            activeTransport.routePoints.map((p) => [p.lat, p.lng] as [number, number]),
            9
          );
          return;
        }

        if (experiences.length > 0) {
          safeFit(
            experiences.map((e) => [e.coords.lat, e.coords.lng] as [number, number]),
            13
          );
        } else {
          safeFit([[destination.coords.lat, destination.coords.lng]], 12);
        }
      } catch {
        // swallow transient layout projection errors during animated mount
      }
    });

    return () => window.cancelAnimationFrame(rafId);
  }, [destination?.id, showRoute, activeTransport?.id, activeTransport?.routePoints, candidateDestinations.length, experiences.length]);

  // Pan subtly to hovered/selected stop
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !activeTargetId || !destination || showRoute) return;
    const size = map.getSize();
    if (!size || size.x < 40 || size.y < 40) return;
    const exp = experiences.find((e) => e.id === activeTargetId);
    if (exp && Number.isFinite(exp.coords.lat) && Number.isFinite(exp.coords.lng)) {
      try {
        map.panTo([exp.coords.lat, exp.coords.lng], { animate: true, duration: 0.4 });
      } catch {
        // ignore transient pan errors
      }
    }
  }, [activeTargetId, destination, experiences, showRoute]);

  const handleRecenter = () => {
    const map = mapRef.current;
    if (!map) return;
    const validPts = (raw: [number, number][]) =>
      raw.filter(([lat, lng]) => Number.isFinite(lat) && Number.isFinite(lng));
    const flyPts = (raw: [number, number][], pad: number, singleZoom: number) => {
      const pts = validPts(raw);
      if (pts.length === 0) {
        map.flyTo(INDIA_CENTER, 4, { duration: 0.6 });
        return;
      }
      if (pts.length === 1) {
        map.flyTo(pts[0], singleZoom, { duration: 0.6 });
        return;
      }
      const bounds = L.latLngBounds(pts).pad(pad);
      if (bounds.isValid()) map.flyToBounds(bounds, { duration: 0.6 });
    };
    if (!destination) {
      if (candidateDestinations.length > 0) {
        flyPts(
          candidateDestinations.map((d) => [d.coords.lat, d.coords.lng] as [number, number]),
          0.24,
          8,
        );
      } else {
        map.flyTo(INDIA_CENTER, 4, { duration: 0.6 });
      }
    } else if (showRoute && activeTransport && activeTransport.routePoints.length > 1) {
      flyPts(
        activeTransport.routePoints.map((p) => [p.lat, p.lng] as [number, number]),
        0.24,
        11,
      );
    } else if (experiences.length > 0) {
      flyPts(
        experiences.map((e) => [e.coords.lat, e.coords.lng] as [number, number]),
        0.26,
        12,
      );
    } else {
      flyPts([[destination.coords.lat, destination.coords.lng]], 0.24, 11);
    }
  };

  return (
    <div
      className={`relative w-full h-full overflow-hidden rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-map-ground)] safar-leaflet ${className}`}
      aria-label="Interactive journey map"
    >
      {/* Subtle topographic SVG contour backdrop shown if external tiles cannot load */}
      <svg
        viewBox="0 0 800 600"
        preserveAspectRatio="xMidYMid slice"
        className={`pointer-events-none absolute inset-0 h-full w-full transition-opacity duration-500 ${
          tilesFailed ? 'opacity-100' : 'opacity-25'
        }`}
        aria-hidden="true"
      >
        <rect width="800" height="600" fill="var(--color-map-ground)" />
        <g fill="none" stroke="var(--color-map-contour)" strokeWidth="1.2">
          <path d="M-40 120 C160 80, 260 220, 440 160 C600 110, 720 40, 860 90" />
          <path d="M-30 190 C180 150, 280 280, 460 220 C620 170, 740 120, 860 160" />
          <path d="M-20 270 C210 220, 310 340, 490 290 C650 240, 760 200, 860 250" />
          <path d="M-20 360 C190 320, 330 430, 520 370 C670 320, 760 310, 860 350" />
          <path d="M-20 450 C200 410, 360 510, 550 460 C680 420, 770 430, 860 470" />
          <circle cx="540" cy="180" r="88" strokeDasharray="3 4" />
          <circle cx="540" cy="180" r="142" opacity="0.6" />
        </g>
        <path
          d="M640 -20 C610 90, 530 150, 470 230 C410 310, 430 400, 360 510 C330 560, 290 590, 250 620"
          fill="none"
          stroke="var(--color-map-water-stroke)"
          strokeWidth="10"
          strokeLinecap="round"
          opacity="0.55"
        />
        <path
          d="M640 -20 C610 90, 530 150, 470 230 C410 310, 430 400, 360 510 C330 560, 290 590, 250 620"
          fill="none"
          stroke="var(--color-map-water)"
          strokeWidth="6"
          strokeLinecap="round"
        />
      </svg>

      {/* Leaflet Interactive Map Canvas */}
      <div ref={containerRef} className="relative z-10 h-full w-full" />

      {/* Top-left stacked high-contrast map pills (never overlap each other when day pills wrap) */}
      <div className="pointer-events-none absolute left-3 right-14 top-3 z-20 flex flex-col items-start gap-2">
        <div className="safar-glass-strong inline-flex items-center gap-2 rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)]/95 px-3 py-1.5 shadow-[var(--shadow-subtle)]">
          <Compass className="h-3.5 w-3.5 shrink-0 text-[var(--color-ink)]" aria-hidden="true" />
          <span className="font-meta text-[11px] font-semibold text-[var(--color-ink)]">
            {destination
              ? destination.coordLabel
              : candidateDestinations[0]
                ? `${candidateDestinations.length} places mapped`
                : 'World view'}
          </span>
        </div>

        {/* Optional day filter pill strip for full Map view */}
        {showLegend && destination && availableDays.length > 0 && onChangeDayFilter && (
          <div className="safar-glass-strong pointer-events-auto flex max-w-full flex-wrap items-center gap-1 rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)]/95 p-1 shadow-[var(--shadow-subtle)]">
            <button
              type="button"
              onClick={() => onChangeDayFilter('all')}
              className={`h-6 rounded-[var(--radius-full)] px-2.5 font-eyebrow text-[0.58rem] transition-colors ${
                dayFilter === 'all'
                  ? 'bg-[var(--color-ink)] text-[var(--color-paper-raised)]'
                  : 'text-[var(--color-ink)]/80 hover:bg-[var(--color-surface)] hover:text-[var(--color-ink)]'
              }`}
            >
              All days
            </button>
            {availableDays.map((d) => (
              <button
                key={d}
                type="button"
                onClick={() => onChangeDayFilter(d)}
                className={`h-6 rounded-[var(--radius-full)] px-2.5 font-eyebrow text-[0.58rem] transition-colors ${
                  dayFilter === d
                    ? 'bg-[var(--color-ink)] text-[var(--color-paper-raised)]'
                    : 'text-[var(--color-ink)]/80 hover:bg-[var(--color-surface)] hover:text-[var(--color-ink)]'
                }`}
              >
                Day {String(d).padStart(2, '0')}
              </button>
            ))}
          </div>
        )}

        {/* Optional compact saved / stay / route legend */}
        {showLegend && destination && (
          <div className="safar-glass-strong hidden sm:inline-flex items-center gap-3 rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)]/95 px-3 py-1 text-[11px] font-medium text-[var(--color-ink)] shadow-[var(--shadow-subtle)]">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full border-2 border-[var(--color-forest)] bg-[var(--color-paper-raised)]" />
              Saved / in trip
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="inline-flex h-4 w-4 items-center justify-center rounded-full bg-[var(--color-surface)] font-meta text-[9px] font-semibold text-[var(--color-ink)]">
                S
              </span>
              Stay
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-0.5 w-4 rounded-full bg-[var(--color-accent)] ring-1 ring-[var(--color-ink)]/50" />
              Route
            </span>
          </div>
        )}
      </div>

      {/* Offline tile transparency notice */}
      {tilesFailed && (
        <div className="pointer-events-none absolute left-3 bottom-3 z-20 rounded-[var(--radius-sm)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)]/95 px-2.5 py-1 text-[11px] font-medium text-[var(--color-ink)] shadow-[var(--shadow-subtle)]">
          Offline contour view · pins & coordinates remain live
        </div>
      )}

      {/* High-contrast frosted-glass map controls */}
      <div className="absolute right-3 top-3 z-20 flex flex-col gap-1.5">
        <button
          type="button"
          onClick={() => mapRef.current?.zoomIn()}
          aria-label="Zoom in"
          className="safar-glass-strong inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-md)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)]/95 text-[var(--color-ink)] shadow-[var(--shadow-subtle)] transition-colors hover:bg-[var(--color-accent)]"
        >
          <Plus className="h-3.5 w-3.5" aria-hidden="true" />
        </button>
        <button
          type="button"
          onClick={() => mapRef.current?.zoomOut()}
          aria-label="Zoom out"
          className="safar-glass-strong inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-md)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)]/95 text-[var(--color-ink)] shadow-[var(--shadow-subtle)] transition-colors hover:bg-[var(--color-accent)]"
        >
          <Minus className="h-3.5 w-3.5" aria-hidden="true" />
        </button>
        <button
          type="button"
          onClick={handleRecenter}
          aria-label="Recenter map"
          title="Recenter map"
          className="safar-glass-strong inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-md)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)]/95 text-[var(--color-ink)] shadow-[var(--shadow-subtle)] transition-colors hover:bg-[var(--color-accent)]"
        >
          <Layers className="h-3.5 w-3.5" aria-hidden="true" />
        </button>
      </div>

      {/* Subtle high-contrast bottom-right scale context positioned cleanly above attribution */}
      <div className="safar-glass-strong pointer-events-none absolute bottom-7 right-3 z-20 flex max-w-[calc(100%-1.5rem)] items-center gap-2 rounded-[var(--radius-full)] border border-[var(--color-border-strong)] bg-[var(--color-paper-raised)]/95 px-3 py-1 shadow-[var(--shadow-subtle)]">
        <span className="font-meta text-[11px] font-medium text-[var(--color-ink)]">{mapZoomLabel}</span>
        {showRoute && activeTransport && (
          <>
            <span className="h-3 w-px shrink-0 bg-[var(--color-border-strong)]" aria-hidden="true" />
            <span className="truncate text-[11px] font-semibold text-[var(--color-ink)]">
              {activeTransport.originHub} to {destination?.name}
            </span>
          </>
        )}
      </div>
    </div>
  );
}
