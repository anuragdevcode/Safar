"""Single source of truth for Safar's 10 Indian languages (+ English = 11 Sarvam languages).

Every code maps to:
- ``saaras:v4`` streaming ASR (auto-detected with ``language-code=unknown`` or explicit code)
- ``sarvam-105b-conversations`` / ``sarvam-105b`` LLM understanding & native-script responses
- Verified ``bulbul:v4-flash`` persona voice IDs (note: Odia uses ``od-IN`` with ``_or_`` voice IDs)
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class LanguageSpec:
    code: str
    name: str
    native_name: str
    tts_speaker: str
    script_name: str
    is_indian: bool = True


SUPPORTED_LANGUAGES: tuple[LanguageSpec, ...] = (
    LanguageSpec("hi-IN", "Hindi", "हिन्दी", "simran_hi_conversation", "Devanagari"),
    LanguageSpec("bn-IN", "Bengali", "বাংলা", "arnab_bn_conversation", "Bengali"),
    LanguageSpec("ta-IN", "Tamil", "தமிழ்", "nila_ta_customer", "Tamil"),
    LanguageSpec("te-IN", "Telugu", "తెలుగు", "kavitha_te_conversation", "Telugu"),
    LanguageSpec("gu-IN", "Gujarati", "ગુજરાતી", "pooja_gu_customer", "Gujarati"),
    LanguageSpec("kn-IN", "Kannada", "ಕನ್ನಡ", "chaitra_kn_conversation", "Kannada"),
    LanguageSpec("ml-IN", "Malayalam", "മലയാളം", "anagha_ml_companion", "Malayalam"),
    LanguageSpec("mr-IN", "Marathi", "मराठी", "ishita_mr_conversational", "Devanagari"),
    LanguageSpec("pa-IN", "Punjabi", "ਪੰਜਾਬੀ", "anand_pa_conversation", "Gurmukhi"),
    LanguageSpec("od-IN", "Odia", "ଓଡ଼ିଆ", "ipsita_or_customer", "Odia"),
    LanguageSpec("en-IN", "English (India)", "English", "simran_en_customer", "Latin", False),
)

INDIAN_LANGUAGES: tuple[LanguageSpec, ...] = tuple(
    lang for lang in SUPPORTED_LANGUAGES if lang.is_indian
)
LANGUAGE_BY_CODE: dict[str, LanguageSpec] = {lang.code: lang for lang in SUPPORTED_LANGUAGES}
LANGUAGE_CODES: frozenset[str] = frozenset(LANGUAGE_BY_CODE.keys())

_SCRIPT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("bn-IN", re.compile(r"[\u0980-\u09FF]")),
    ("pa-IN", re.compile(r"[\u0A00-\u0A7F]")),
    ("gu-IN", re.compile(r"[\u0A80-\u0AFF]")),
    ("od-IN", re.compile(r"[\u0B00-\u0B7F]")),
    ("ta-IN", re.compile(r"[\u0B80-\u0BFF]")),
    ("te-IN", re.compile(r"[\u0C00-\u0C7F]")),
    ("kn-IN", re.compile(r"[\u0C80-\u0CFF]")),
    ("ml-IN", re.compile(r"[\u0D00-\u0D7F]")),
)
_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_MARATHI_MARKERS_RE = re.compile(
    r"(आहे|आहेत|माझ्या|माझा|माझी|पाहिजे|प्रवास|दिवस|लोकांसाठी|जायचे|सांगा|पुणे|मराठी|खर्च|मित्र)"
)
_HINGLISH_RE = re.compile(
    r"\b(hum|mujhe|chahiye|jaana|jana|batao|kahan|kaise|karna|karo|dost|kitne|paisa|yatra)\b",
    re.IGNORECASE,
)


def normalize_language_code(code: str | None) -> str:
    if code and code in LANGUAGE_BY_CODE:
        return code
    return "en-IN"


def speaker_for_language(code: str | None, *, default_en_speaker: str | None = None) -> str:
    """Return the verified native ``bulbul:v4-flash`` persona ID for ``code``."""
    norm = normalize_language_code(code)
    if norm == "en-IN" and default_en_speaker:
        return default_en_speaker
    return LANGUAGE_BY_CODE[norm].tts_speaker


def detect_language(text: str, preferred: str = "en-IN") -> tuple[str, bool]:
    """Detect ``(bcp47_code, is_hinglish)`` from Unicode script, falling back to ``preferred``."""
    pref = normalize_language_code(preferred)
    for code, pattern in _SCRIPT_PATTERNS:
        if pattern.search(text):
            return code, False
    if _DEVANAGARI_RE.search(text):
        if pref == "mr-IN" or _MARATHI_MARKERS_RE.search(text):
            return "mr-IN", False
        return "hi-IN", False
    if _HINGLISH_RE.search(text):
        return "hi-IN", True
    return pref, False


def response_instruction_for(code: str, *, is_hinglish: bool = False) -> str:
    """Return an explicit native-script reply instruction for Sarvam 105B."""
    if is_hinglish:
        return "Respond in warm conversational Hinglish (Hindi-English mix) using Latin script."
    spec = LANGUAGE_BY_CODE.get(code, LANGUAGE_BY_CODE["en-IN"])
    if spec.code == "en-IN":
        return "Respond only in English. Use Latin script throughout."
    return (
        f"Respond strictly in {spec.name} ({spec.native_name}) using {spec.script_name} script. "
        "Keep proper nouns, numbers, and place names clear and readable."
    )


def serialize_languages() -> list[dict[str, object]]:
    return [
        {
            "code": lang.code,
            "name": lang.name,
            "nativeName": lang.native_name,
            "script": lang.script_name,
            "ttsSpeaker": lang.tts_speaker,
            "isIndian": lang.is_indian,
        }
        for lang in SUPPORTED_LANGUAGES
    ]
