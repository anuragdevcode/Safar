import dotenv from 'dotenv';
import { existsSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const currentDir = dirname(fileURLToPath(import.meta.url));
// Load sarvam-voice-harness/.env under both `tsx src/index.ts` (3 up) and compiled `dist/server/src/index.js` (5 up).
const envPath = [
  resolve(currentDir, '../../../.env'),
  resolve(currentDir, '../../../../../.env'),
].find((p) => existsSync(p));
if (envPath) dotenv.config({ path: envPath });

const apiKey = (process.env.SARVAM_API_KEY ?? '').trim();
const explicitMock = (process.env.MOCK_MODE ?? 'true').trim().toLowerCase();
const mockRequested = explicitMock === 'true' || explicitMock === '1';
if (!mockRequested && !apiKey) {
  console.warn(
    '[sarvam-voice-harness] MOCK_MODE=false requested, but SARVAM_API_KEY is empty — falling back to mock mode.',
  );
}

export const config = {
  port: Number(process.env.PORT ?? 8787),
  clientOrigin: process.env.CLIENT_ORIGIN ?? 'http://localhost:5174',
  apiKey,
  mockMode: mockRequested || !apiKey,
  models: {
    asr: process.env.SARVAM_ASR_MODEL ?? 'saaras:v4',
    router: process.env.SARVAM_ROUTER_MODEL ?? 'sarvam-prism',
    fastLlm: process.env.SARVAM_FAST_LLM_MODEL ?? 'sarvam-105b-conversations',
    deepLlm: process.env.SARVAM_DEEP_LLM_MODEL ?? 'sarvam-105b',
    tts: process.env.SARVAM_TTS_MODEL ?? 'bulbul:v4-flash',
  },
  asr: {
    language: process.env.SARVAM_ASR_LANGUAGE ?? 'unknown',
    mode: process.env.SARVAM_ASR_MODE ?? 'codemix',
    sampleRate: 16000,
  },
  tts: {
    speaker: process.env.SARVAM_TTS_SPEAKER ?? 'simran_en_customer',
    language: process.env.SARVAM_TTS_LANGUAGE ?? 'en-IN',
    sampleRate: Number(process.env.SARVAM_TTS_SAMPLE_RATE ?? 22050),
  },
};
