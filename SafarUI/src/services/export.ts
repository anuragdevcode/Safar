import type { DestinationProfile, ItineraryStop, TripState } from '../types/trip';
import { computeBudget, formatINR, getSelectedStay, getSelectedTransport } from './budget';

export function formatShareSummary(
  trip: TripState,
  dest: DestinationProfile,
  stops: ItineraryStop[]
): string {
  const budget = computeBudget(trip);
  const transport = getSelectedTransport(trip, dest);
  const stay = getSelectedStay(trip, dest);

  const lines: string[] = [
    `SAFAR · ${dest.name}, ${dest.region}`,
    `${trip.origin} → ${dest.name} · ${trip.travellers} travellers · ${trip.month} · ${trip.days} days`,
    `Target budget: ${formatINR(trip.budgetPerPerson)}/person`,
    `Estimated total: ${formatINR(budget.totalPerPerson)}/person (${formatINR(budget.groupTotal)} group) — sample estimates, verify before booking`,
    '',
    `Transit: ${transport.label} (${transport.duration}, ${formatINR(transport.costPerPersonRoundTrip)} round-trip est.)`,
    `Stay: ${stay.name} (${stay.area})`,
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
  stops: ItineraryStop[]
): void {
  const year = 2027;
  const monthNames = [
    'January', 'February', 'March', 'April', 'May', 'June',
    'July', 'August', 'September', 'October', 'November', 'December',
  ];
  const monthIdx = Math.max(0, monthNames.indexOf(trip.month));
  const pad = (n: number) => String(n).padStart(2, '0');

  const events = stops.map((stop, idx) => {
    const dayNum = 12 + stop.day - 1;
    const [hh, mm] = stop.time.split(':').map((v) => parseInt(v, 10) || 9);
    const start = `${year}${pad(monthIdx + 1)}${pad(dayNum)}T${pad(hh)}${pad(mm)}00`;
    const endHour = Math.min(23, hh + 2);
    const end = `${year}${pad(monthIdx + 1)}${pad(dayNum)}T${pad(endHour)}${pad(mm)}00`;
    return [
      'BEGIN:VEVENT',
      `UID:safar-${trip.id}-${idx}@safar.app`,
      `DTSTART:${start}`,
      `DTEND:${end}`,
      `SUMMARY:${stop.title.replace(/,/g, '\\,')}`,
      `LOCATION:${stop.area.replace(/,/g, '\\,')}, ${dest.name}`,
      `DESCRIPTION:${stop.note.replace(/\n/g, ' ')}`,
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
