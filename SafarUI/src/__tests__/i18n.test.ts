import test from 'node:test';
import assert from 'node:assert/strict';
import { SUPPORTED_LANGUAGES, INDIAN_LANGUAGE_COUNT } from '../constants/languages';
import { UI_STRINGS, getStrings } from '../constants/i18n';

test('supports English + all 10 Indian languages', () => {
  assert.equal(SUPPORTED_LANGUAGES.length, 11);
  assert.equal(INDIAN_LANGUAGE_COUNT, 10);
  const codes = SUPPORTED_LANGUAGES.map((l) => l.code);
  assert.ok(codes.includes('en-IN'));
  assert.ok(codes.includes('hi-IN'));
  assert.ok(codes.includes('od-IN'));
});

test('i18n dictionary has exact key parity across all 11 languages with non-empty strings', () => {
  const baseKeys = Object.keys(UI_STRINGS['en-IN']).sort();
  assert.ok(baseKeys.length >= 40, 'Expected rich UI chrome coverage');

  for (const lang of SUPPORTED_LANGUAGES) {
    const entry = UI_STRINGS[lang.code];
    assert.ok(entry, `Missing UI_STRINGS entry for ${lang.code}`);
    const keys = Object.keys(entry).sort();
    assert.deepEqual(keys, baseKeys, `Key mismatch for ${lang.code}`);
    for (const k of baseKeys) {
      const value = entry[k as keyof typeof entry];
      assert.equal(typeof value, 'string', `${lang.code}.${k} must be a string`);
      assert.ok(value.trim().length > 0, `${lang.code}.${k} must not be empty`);
    }
  }
});

test('Indic languages use native scripts on key CTAs and arrival headline', () => {
  for (const lang of SUPPORTED_LANGUAGES.filter((l) => l.isIndian)) {
    const s = getStrings(lang.code);
    assert.notEqual(
      s.tryLiveDemo,
      UI_STRINGS['en-IN'].tryLiveDemo,
      `${lang.code}.tryLiveDemo should be localized`,
    );
    assert.notEqual(
      s.whereToNext,
      UI_STRINGS['en-IN'].whereToNext,
      `${lang.code}.whereToNext should be localized`,
    );
  }
  assert.equal(getStrings(null).tryLiveDemo, UI_STRINGS['en-IN'].tryLiveDemo);
});
