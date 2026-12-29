"""Centralized settings for the Sarvam dual-brain voice harness.

All voice-harness model IDs, tuning knobs, prosody maps, and feature flags live
here while reusing Safar's core ``SARVAM_API_KEY`` and ``SAFAR_ENABLE_SARVAM``
opt-in from ``safar.config``.
"""

import os
from dataclasses import dataclass

from ..config import sarvam_ready, stt_language, stt_mode
from ..languages import normalize_language_code, speaker_for_language, stt_realtime_lang_code

AUDIO_HEADER_BYTES = 12
MAX_PCM_CHUNK_BYTES = 60_000  # Sample-aligned ceiling safely below uvicorn's 128 KiB WS frame cap.
BACKCHANNEL_TURN_BASE = 100_000

DELEGATION_ACK_PHRASES: tuple[str, ...] = (
    "Got it, I'm putting that together in the background. Feel free to keep chatting while it runs.",
    "On it. I'll update your trip in the background and let you know the moment it's ready.",
    "Sure thing, working on that now. Ask me anything else in the meantime.",
)

DELEGATION_ACK_BY_LANG: dict[str, str] = {
    "en-IN": "Got it, I'm putting that together in the background. Feel free to keep chatting while it runs.",
    "hi-IN": "समझ गया, मैं इसे बैकग्राउंड में तैयार कर रहा हूँ। तब तक आप बात जारी रख सकते हैं।",
    "bn-IN": "বুঝেছি, আমি এটা ব্যাকগ্রাউন্ডে তৈরি করছি। ততক্ষণ আপনি কথা চালিয়ে যেতে পারেন।",
    "ta-IN": "புரிந்தது, இதை பின்னணியில் தயாரிக்கிறேன். அதுவரை நீங்கள் தொடர்ந்து பேசலாம்.",
    "te-IN": "అర్థమైంది, నేను దీన్ని బ్యాక్‌గ్రౌండ్‌లో సిద్ధం చేస్తున్నాను. ఈలోపు మీరు మాట్లాడవచ్చు.",
    "gu-IN": "સમજાઈ ગયું, હું આ બેકગ્રાઉન્ડમાં તૈયાર કરી રહ્યો છું. ત્યાં સુધી તમે વાત ચાલુ રાખી શકો છો.",
    "kn-IN": "ಅರ್ಥವಾಯಿತು, ಇದನ್ನು ಹಿನ್ನೆಲೆಯಲ್ಲಿ ಸಿದ್ಧಪಡಿಸುತ್ತಿದ್ದೇನೆ. ಅಷ್ಟರಲ್ಲಿ ನೀವು ಮಾತನಾಡಬಹುದು.",
    "ml-IN": "മനസ്സിലായി, ഞാൻ ഇത് പശ്ചാത്തലത്തിൽ തയ്യാറാക്കുകയാണ്. അതുവരെ നിങ്ങൾക്ക് സംസാരിക്കാം.",
    "mr-IN": "समजलं, मी हे बॅकग्राउंडमध्ये तयार करत आहे. तोपर्यंत तुम्ही बोलू शकता.",
    "pa-IN": "ਸਮਝ ਗਿਆ, ਮੈਂ ਇਹ ਬੈਕਗ੍ਰਾਊਂਡ ਵਿੱਚ ਤਿਆਰ ਕਰ ਰਿਹਾ ਹਾਂ। ਉਦੋਂ ਤੱਕ ਤੁਸੀਂ ਗੱਲ ਜਾਰੀ ਰੱਖ ਸਕਦੇ ਹੋ।",
    "od-IN": "ବୁଝିଗଲି, ମୁଁ ଏହାକୁ ବ୍ୟାକଗ୍ରାଉଣ୍ଡରେ ପ୍ରସ୍ତୁତ କରୁଛି। ସେପର୍ଯ୍ୟନ୍ତ ଆପଣ କଥାବାର୍ତ୍ତା ଜାରି ରଖିପାରିବେ।",
}

HINGLISH_DELEGATION_ACK = (
    "Samajh gaya, main ise background mein ready kar raha hoon. Tab tak aap pooch sakte hain."
)

DELEGATION_PROGRESS_BY_LANG: dict[str, str] = {
    "en-IN": "Still checking the live options. I'll update you as soon as it's ready.",
    "hi-IN": "मैं अभी भी लाइव विकल्पों की जाँच कर रहा हूँ। तैयार होते ही आपको बताता हूँ।",
    "bn-IN": "আমি এখনও লাইভ অপশনগুলো যাচাই করছি। প্রস্তুত হলেই আপনাকে জানাব।",
    "ta-IN": "நான் இன்னும் நேரடி விருப்பங்களைச் சரிபார்க்கிறேன். தயாராகும் போது உடனே சொல்கிறேன்.",
    "te-IN": "నేను ఇంకా లైవ్ ఎంపికలను తనిఖీ చేస్తున్నాను. సిద్ధమైన వెంటనే మీకు చెబుతాను.",
    "gu-IN": "હું હજી લાઇવ વિકલ્પો તપાસી રહ્યો છું. તૈયાર થતાં જ તમને જણાવીશ.",
    "kn-IN": "ನಾನು ಇನ್ನೂ ಲೈವ್ ಆಯ್ಕೆಗಳನ್ನು ಪರಿಶೀಲಿಸುತ್ತಿದ್ದೇನೆ. ಸಿದ್ಧವಾದ ತಕ್ಷಣ ನಿಮಗೆ ತಿಳಿಸುತ್ತೇನೆ.",
    "ml-IN": "ഞാൻ ഇപ്പോഴും ലൈവ് ഓപ്ഷനുകൾ പരിശോധിക്കുകയാണ്. തയ്യാറായാൽ ഉടൻ അറിയിക്കാം.",
    "mr-IN": "मी अजूनही लाइव्ह पर्याय तपासत आहे. तयार झाल्यावर लगेच सांगेन.",
    "pa-IN": "ਮੈਂ ਅਜੇ ਵੀ ਲਾਈਵ ਵਿਕਲਪ ਚੈੱਕ ਕਰ ਰਿਹਾ ਹਾਂ। ਤਿਆਰ ਹੁੰਦੇ ਹੀ ਤੁਹਾਨੂੰ ਦੱਸਾਂਗਾ।",
    "od-IN": "ମୁଁ ଏବେ ବି ଲାଇଭ୍ ବିକଳ୍ପଗୁଡ଼ିକ ଯାଞ୍ଚ କରୁଛି। ପ୍ରସ୍ତୁତ ହେଲେ ଆପଣଙ୍କୁ ଜଣାଇବି।",
}

HINGLISH_DELEGATION_PROGRESS = (
    "Main abhi bhi live options check kar raha hoon. Ready hote hi bata dunga."
)

PROSODY_FOR_TONE: dict[str, dict[str, float]] = {
    "excited": {"pace": 1.10, "pitch": 0.14, "loudness": 0.96, "temperature": 0.75},
    "curious": {"pace": 1.02, "pitch": 0.11, "loudness": 0.86, "temperature": 0.70},
    "empathetic": {"pace": 0.90, "pitch": -0.06, "loudness": 0.76, "temperature": 0.55},
    "thoughtful": {"pace": 0.94, "pitch": -0.03, "loudness": 0.80, "temperature": 0.55},
    "warm": {"pace": 0.99, "pitch": 0.04, "loudness": 0.82, "temperature": 0.65},
    "calm": {"pace": 0.96, "pitch": 0.00, "loudness": 0.78, "temperature": 0.55},
}

VALID_BACKCHANNEL_TONES = frozenset(PROSODY_FOR_TONE.keys())


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    try:
        return float(raw) if raw else default
    except ValueError:
        return default


def _env_str(name: str, default: str) -> str:
    return os.getenv(name, "").strip() or default


@dataclass(frozen=True)
class VoiceHarnessSettings:
    """Dynamic snapshot of voice harness runtime configuration."""

    @property
    def api_key(self) -> str:
        return os.getenv("SARVAM_API_KEY", "").strip()

    @property
    def mock_mode(self) -> bool:
        return _env_bool("VOICE_MOCK_MODE", False) or not sarvam_ready()

    @property
    def asr_model(self) -> str:
        return _env_str("VOICE_ASR_MODEL", _env_str("SARVAM_STT_MODEL", "saaras:v4"))

    @property
    def asr_realtime(self) -> bool:
        return _env_bool("SARVAM_ASR_REALTIME", False)

    @property
    def asr_language(self) -> str:
        raw = _env_str("VOICE_ASR_LANGUAGE", stt_language())
        return stt_realtime_lang_code(raw)

    @property
    def asr_mode(self) -> str:
        return _env_str("VOICE_ASR_MODE", stt_mode())

    @property
    def asr_sample_rate(self) -> int:
        return 16_000

    @property
    def router_model(self) -> str:
        return _env_str("VOICE_ROUTER_MODEL", "sarvam-prism")

    @property
    def fast_llm_model(self) -> str:
        return _env_str("VOICE_FAST_LLM_MODEL", "sarvam-105b-conversations")

    @property
    def deep_llm_model(self) -> str:
        return _env_str("VOICE_DEEP_LLM_MODEL", _env_str("SARVAM_LLM_MODEL", "sarvam-105b"))

    @property
    def tts_model(self) -> str:
        return _env_str("VOICE_TTS_MODEL", "bulbul:v4-flash")

    @property
    def tts_speaker(self) -> str:
        return _env_str("VOICE_TTS_SPEAKER", "aparna_en_companion")

    def speaker_for(
        self,
        language_code: str | None,
        *,
        is_hinglish: bool = False,
    ) -> str:
        norm = normalize_language_code(language_code or self.tts_language)
        return speaker_for_language(
            norm,
            default_en_speaker=self.tts_speaker if norm == "en-IN" else None,
            is_hinglish=is_hinglish,
        )

    @property
    def tts_language(self) -> str:
        return _env_str("VOICE_TTS_LANGUAGE", "en-IN")

    @property
    def tts_sample_rate(self) -> int:
        return _env_int("VOICE_TTS_SAMPLE_RATE", 22_050)

    @property
    def speculative_llm(self) -> bool:
        return _env_bool("SPECULATIVE_LLM", True)

    @property
    def first_clause_words(self) -> int:
        return _env_int("VOICE_FIRST_CLAUSE_WORDS", 5)

    @property
    def clause_words(self) -> int:
        return _env_int("VOICE_CLAUSE_WORDS", 12)

    @property
    def speech_eagerness(self) -> str:
        """Semantic turn-taking eagerness: low, medium (default), or high."""
        raw = _env_str("VOICE_SPEECH_EAGERNESS", "medium").lower()
        return raw if raw in ("low", "medium", "high") else "medium"

    @property
    def hold_auto_resume_sec(self) -> float:
        """Pause budget after an unfinished utterance before Safar resumes the turn."""
        override = _env_float("VOICE_TURN_HOLD_SEC", -1.0)
        if override >= 0:
            return override
        return {"low": 3.2, "medium": 2.2, "high": 1.4}[self.speech_eagerness]

    @property
    def router_continue_threshold(self) -> float:
        """Confidence needed before holding the floor on a trailing-off utterance."""
        return {"low": 0.78, "medium": 0.85, "high": 0.92}[self.speech_eagerness]

    @property
    def interim_barge_in(self) -> bool:
        return _env_bool("VOICE_INTERIM_BARGE_IN", True)

    @property
    def job_progress_sec(self) -> float:
        """Delay before one concise spoken progress update for a long background task."""
        return max(0.0, _env_float("VOICE_JOB_PROGRESS_SEC", 8.0))

    @property
    def backchannel_cooldown_sec(self) -> float:
        return 4.2

    @property
    def backchannel_monologue_sec(self) -> float:
        return 3.8

    @property
    def models(self) -> dict[str, str]:
        return {
            "asr": self.asr_model,
            "router": self.router_model,
            "fastLlm": self.fast_llm_model,
            "deepLlm": self.deep_llm_model,
            "tts": self.tts_model,
        }


voice_settings = VoiceHarnessSettings()
