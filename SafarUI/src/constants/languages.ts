export type LanguageCode =
  | 'en-IN'
  | 'hi-IN'
  | 'bn-IN'
  | 'ta-IN'
  | 'te-IN'
  | 'gu-IN'
  | 'kn-IN'
  | 'ml-IN'
  | 'mr-IN'
  | 'pa-IN'
  | 'od-IN';

export interface LanguageOption {
  code: LanguageCode;
  name: string;
  nativeName: string;
  script: string;
  isIndian: boolean;
}

/**
 * All 10 Indian languages supported across Sarvam AI (Saaras v4 ASR,
 * Sarvam 105B LLM, Bulbul v4 Flash TTS) plus Indian English.
 */
export const SUPPORTED_LANGUAGES: readonly LanguageOption[] = [
  { code: 'en-IN', name: 'English (India)', nativeName: 'English', script: 'Latin', isIndian: false },
  { code: 'hi-IN', name: 'Hindi', nativeName: 'हिन्दी', script: 'Devanagari', isIndian: true },
  { code: 'bn-IN', name: 'Bengali', nativeName: 'বাংলা', script: 'Bengali', isIndian: true },
  { code: 'ta-IN', name: 'Tamil', nativeName: 'தமிழ்', script: 'Tamil', isIndian: true },
  { code: 'te-IN', name: 'Telugu', nativeName: 'తెలుగు', script: 'Telugu', isIndian: true },
  { code: 'gu-IN', name: 'Gujarati', nativeName: 'ગુજરાતી', script: 'Gujarati', isIndian: true },
  { code: 'kn-IN', name: 'Kannada', nativeName: 'ಕನ್ನಡ', script: 'Kannada', isIndian: true },
  { code: 'ml-IN', name: 'Malayalam', nativeName: 'മലയാളം', script: 'Malayalam', isIndian: true },
  { code: 'mr-IN', name: 'Marathi', nativeName: 'मराठी', script: 'Devanagari', isIndian: true },
  { code: 'pa-IN', name: 'Punjabi', nativeName: 'ਪੰਜਾਬੀ', script: 'Gurmukhi', isIndian: true },
  { code: 'od-IN', name: 'Odia', nativeName: 'ଓଡ଼ିଆ', script: 'Odia', isIndian: true },
] as const;

export const INDIAN_LANGUAGE_COUNT = SUPPORTED_LANGUAGES.filter((l) => l.isIndian).length;
