import type { DestinationProfile, ItineraryStop, TripState } from '../types/trip';
import {
  computeBudget,
  formatINR,
  getSelectedStay,
  getSelectedTransport,
  isOvernightTransit,
  summarizeTripProvenance,
} from './budget';

export function formatShareSummary(
  trip: TripState,
  dest: DestinationProfile,
  stops: ItineraryStop[]
): string {
  const budget = computeBudget(trip, { [dest.id]: dest });
  const prov = summarizeTripProvenance(trip, { [dest.id]: dest });
  const transport = getSelectedTransport(trip, dest);
  const stay = getSelectedStay(trip, dest);
  const note =
    prov?.status === 'live' && !prov.isSandbox
      ? 'live provider quotes, verify before booking'
      : prov?.status === 'sandbox'
        ? 'sandbox test fares, verify live prices before booking'
        : 'planning estimates, verify before booking';

  const lines: string[] = [
    `SAFAR · ${dest.name}, ${dest.region}${dest.country && dest.country !== dest.region ? `, ${dest.country}` : ''}`,
    `${trip.origin} → ${dest.name} · ${trip.travellers} travellers · ${trip.month} · ${trip.days} days`,
    `Target budget: ${formatINR(trip.budgetPerPerson)}/person`,
    `Estimated total: ${formatINR(budget.totalPerPerson)}/person (${formatINR(budget.groupTotal)} group) — ${note}`,
    '',
    ...(transport
      ? [`Transit: ${transport.label} (${transport.duration}, ${transport.available === false ? 'unavailable' : `${formatINR(transport.costPerPersonRoundTrip)} round-trip`})`]
      : []),
    ...(stay ? [`Stay: ${stay.name} (${stay.area})`] : []),
    '',
    'ITINERARY',
  ];

  const days = Array.from(new Set(stops.map((s) => s.day))).sort((a, b) => a - b);
  for (const day of days) {
    lines.push(`\nDay ${day}`);
    for (const stop of stops.filter((s) => s.day === day)) {
      const price = stop.costPerPerson > 0 ? ` · ${formatINR(stop.costPerPerson)} est.` : ' · Free';
      lines.push(`  ${stop.time}  ${stop.title} (${stop.duration})${price}`);
    }
  }

  return lines.join('\n');
}

export function downloadCalendarIcs(
  trip: TripState,
  dest: DestinationProfile,
  stops: ItineraryStop[],
  firstDay: string,
): void {
  const [year, month, day] = firstDay.split('-').map(Number);
  const escape = (text: string) => text.replace(/\\/g, '\\\\').replace(/[\r\n]+/g, '\\n').replace(/[,;]/g, '\\$&');
  const stamp = (d: Date) => d.toISOString().replace(/[-:]/g, '').slice(0, 15);
  const now = stamp(new Date()) + 'Z';
  const transport = getSelectedTransport(trip, dest);
  const events = stops.map((stop, idx) => {
    const previousNight = Boolean(
      stop.id.startsWith('stop-dep-') && isOvernightTransit(transport)
    );
    const timeMatch = stop.time.match(/^(\d{1,2}):(\d{2})$/);
    const hours = timeMatch ? Number(timeMatch[1]) : 9;
    const minutes = timeMatch ? Number(timeMatch[2]) : 0;
    const hoursMatch = stop.duration.match(/(\d+(?:\.\d+)?)\s*h(?:ours?|rs?)?\b/i);
    const minsMatch = stop.duration.match(/(\d+)\s*m(?:ins?|inutes?)?\b/i);
    const duration =
      Math.round((hoursMatch ? Number(hoursMatch[1]) : 0) * 60) +
      (minsMatch ? Number(minsMatch[1]) : 0);
    // Floating destination-local times. UTC arithmetic handles midnight and month rollovers.
    const start = new Date(Date.UTC(year, month - 1, day + stop.day - 1 - Number(previousNight), hours, minutes));
    const end = new Date(start.getTime() + (duration || 60) * 60000);
    return [
      'BEGIN:VEVENT',
      `UID:safar-${trip.id}-${idx}@safar.app`,
      `DTSTAMP:${now}`,
      `DTSTART:${stamp(start)}`,
      `DTEND:${stamp(end)}`,
      `SUMMARY:${escape(stop.title)}`,
      `LOCATION:${escape(stop.area + ', ' + dest.name)}`,
      `DESCRIPTION:${escape(stop.note)}`,
      'END:VEVENT',
    ].join('\r\n');
  });

  const ics = [
    'BEGIN:VCALENDAR',
    'VERSION:2.0',
    'PRODID:-//Safar//Travel Companion//EN',
    ...events,
    'END:VCALENDAR',
  ].join('\r\n');

  const blob = new Blob([ics], { type: 'text/calendar;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `safar-${dest.id}-${trip.month.toLowerCase()}.ics`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
