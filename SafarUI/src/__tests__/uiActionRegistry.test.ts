import test from 'node:test';
import assert from 'node:assert/strict';
import { executeUiAction, listRegisteredUiActions } from '../actions/uiActionRegistry';

test('uiActionRegistry exposes exactly 21 validated UI actions', () => {
  const actions = listRegisteredUiActions();
  assert.equal(actions.length, 21, `Expected 21 actions, found ${actions.length}`);
  const names = new Set(actions.map((a) => a.name));
  for (const required of [
    'setDestination',
    'updateTripDetails',
    'updateItineraryItem',
    'requestUserConfirmation',
    'navigateView',
    'patchDestinationMeta',
    'highlightCard',
  ]) {
    assert.ok(names.has(required), `Missing action ${required}`);
  }
});

test('uiActionRegistry safely rejects unknown actions and malformed payloads', async () => {
  const unknown = await executeUiAction('deleteAllTripsEvil', {});
  assert.equal(unknown.ok, false);
  assert.match(unknown.error ?? '', /unknown/i);

  const badPayload = await executeUiAction('navigateView', { view: 'nonexistent-view' });
  assert.equal(badPayload.ok, false);
  assert.match(badPayload.error ?? '', /invalid payload/i);
});
