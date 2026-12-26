import test from 'node:test';
import assert from 'node:assert/strict';
import {
  buildBookingDeepLinks,
  buildStaySearchUrl,
  formatFreshness,
  isIndiaDestination,
  resolveProvenanceStatus,
} from '../components/PriceSourceBadge';

test('resolveProvenanceStatus distinguishes live, sandbox, unavailable, and estimate honestly', () => {
  assert.equal(resolveProvenanceStatus({ available: false }), 'unavailable');
  assert.equal(
    resolveProvenanceStatus({
      provenance: {
        status: 'live',
        provider: 'Duffel',
        source: 'Duffel Sandbox',
        isSandbox: true,
        retrievedAt: new Date().toISOString(),
      },
    }),
    'sandbox',
  );
  assert.equal(
    resolveProvenanceStatus({
      provenance: {
        status: 'live',
        provider: 'LiteAPI',
        source: 'LiteAPI',
        isSandbox: false,
        retrievedAt: new Date().toISOString(),
      },
    }),
    'live',
  );
  assert.equal(resolveProvenanceStatus({ confidence: 'estimated' }), 'estimate');
  assert.equal(resolveProvenanceStatus({ confidence: 'verified' }), 'live');
});

test('formatFreshness handles recent and invalid timestamps safely', () => {
  assert.equal(formatFreshness(undefined), '');
  assert.equal(formatFreshness('not-a-date'), '');
  assert.equal(formatFreshness(new Date(Date.now() - 10_000).toISOString()), 'just now');
  assert.equal(formatFreshness(new Date(Date.now() - 5 * 60_000).toISOString()), '5m ago');
});

test('booking deep links adapt to India vs international destinations', () => {
  assert.equal(isIndiaDestination('India'), true);
  assert.equal(isIndiaDestination('Japan', 'JP'), false);

  const indiaLinks = buildBookingDeepLinks({
    origin: 'Delhi',
    destinationName: 'Rishikesh',
    country: 'India',
    countryCode: 'IN',
  });
  assert.equal(indiaLinks.length, 3);
  assert.ok(indiaLinks.some((l) => l.label.includes('IRCTC')));

  const intlLinks = buildBookingDeepLinks({
    origin: 'Delhi',
    destinationName: 'Tokyo',
    country: 'Japan',
    countryCode: 'JP',
  });
  assert.equal(intlLinks.length, 1);
  assert.match(intlLinks[0].href, /google\.com\/travel\/flights/);

  const stayUrl = buildStaySearchUrl({
    destinationName: 'Gokarna',
    startDate: '2027-01-10',
    travellers: 4,
  });
  assert.match(stayUrl, /booking\.com\/searchresults/);
  assert.match(stayUrl, /group_adults=4/);
});
