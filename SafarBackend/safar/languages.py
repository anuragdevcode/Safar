"""Single source of truth for Safar's 10 Indian languages (+ English = 11 Sarvam languages).

Every code maps to:
- ``saaras:v4`` streaming ASR (auto-detected with ``language-code=unknown`` or explicit code;
  realtime WS / Dictate / Dubbing use ``or-IN`` for Odia)
- ``sarvam-105b-conversations`` / ``sarvam-105b`` LLM understanding & native-script responses
- Verified ``bulbul:v4-flash`` persona voice IDs (Odia uses ``od-IN`` with ``_or_`` voice IDs)
- ``mayura:v1`` / ``sarvam-translate:v1`` and Document AI (Odia uses ``od-IN``)
"""

import re
import unicodedata
from collections import Counter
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
    LanguageSpec("hi-IN", "Hindi", "हिन्दी", "roopa_hi_companion", "Devanagari"),
    LanguageSpec("bn-IN", "Bengali", "বাংলা", "roopa_bn_conversational", "Bengali"),
    LanguageSpec("ta-IN", "Tamil", "தமிழ்", "nila_ta_customer", "Tamil"),
    LanguageSpec("te-IN", "Telugu", "తెలుగు", "sravani_te_companion", "Telugu"),
    LanguageSpec("gu-IN", "Gujarati", "ગુજરાતી", "pooja_gu_conversational", "Gujarati"),
    LanguageSpec("kn-IN", "Kannada", "ಕನ್ನಡ", "chaitra_kn_conversation", "Kannada"),
    LanguageSpec("ml-IN", "Malayalam", "മലയാളം", "anagha_ml_companion", "Malayalam"),
    LanguageSpec("mr-IN", "Marathi", "मराठी", "ishita_mr_conversational", "Devanagari"),
    LanguageSpec("pa-IN", "Punjabi", "ਪੰਜਾਬੀ", "harpreet_pa_narration", "Gurmukhi"),
    LanguageSpec("od-IN", "Odia", "ଓଡ଼ିଆ", "rashmita_or_companion", "Odia"),
    LanguageSpec("en-IN", "English (India)", "English", "aparna_en_companion", "Latin", False),
)
HINGLISH_SPEAKER = "simran_enhi_companion"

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
    if code == "or-IN":
        return "od-IN"
    if code and code in LANGUAGE_BY_CODE:
        return code
    return "en-IN"


def _to_or_in(code: str | None) -> str:
    norm = normalize_language_code(code)
    return "or-IN" if norm == "od-IN" else norm


def tts_lang_code(code: str | None) -> str:
    """BCP-47 code for Bulbul TTS (keeps ``od-IN`` for Odia)."""
    return normalize_language_code(code)


def translate_lang_code(code: str | None) -> str:
    """BCP-47 code for Mayura / Sarvam Translate (keeps ``od-IN`` for Odia)."""
    return normalize_language_code(code)


def doc_ai_lang_code(code: str | None) -> str:
    """BCP-47 code for Document AI (keeps ``od-IN`` for Odia)."""
    return normalize_language_code(code)


def stt_realtime_lang_code(code: str | None) -> str:
    """BCP-47 code for Saaras realtime STT WS (maps ``od-IN`` -> ``or-IN``, preserves ``unknown``)."""
    clean = (code or "").strip()
    if not clean or clean.lower() == "unknown":
        return "unknown"
    return _to_or_in(clean)


def dictate_lang_code(code: str | None) -> str:
    """BCP-47 code for Dictate v1 (maps ``od-IN`` -> ``or-IN``, preserves ``auto``)."""
    clean = (code or "").strip()
    if not clean or clean.lower() == "auto":
        return "auto"
    return _to_or_in(clean)


def dubbing_lang_code(code: str | None) -> str:
    """BCP-47 code for Content Studio Dubbing (maps ``od-IN`` -> ``or-IN``)."""
    return _to_or_in(code)


_SCRIPT_RANGES: dict[str, tuple[tuple[int, int], ...]] = {
    "hi-IN": ((0x0900, 0x097F),),
    "mr-IN": ((0x0900, 0x097F),),
    "bn-IN": ((0x0980, 0x09FF),),
    "pa-IN": ((0x0A00, 0x0A7F),),
    "gu-IN": ((0x0A80, 0x0AFF),),
    "od-IN": ((0x0B00, 0x0B7F),),
    "ta-IN": ((0x0B80, 0x0BFF),),
    "te-IN": ((0x0C00, 0x0C7F),),
    "kn-IN": ((0x0C80, 0x0CFF),),
    "ml-IN": ((0x0D00, 0x0D7F),),
    "en-IN": ((0x0041, 0x005A), (0x0061, 0x007A), (0x00C0, 0x024F)),
}

_INDIC_DIGIT_TABLE = str.maketrans(
    "०१२३४५६७८९"  # Devanagari
    "০১২৩৪৫৬৭৮৯"  # Bengali
    "੦੧੨੩੪੫੬੭੮੯"  # Gurmukhi
    "૦૧૨૩૪૫૬૭૮૯"  # Gujarati
    "୦୧୨୩୪୫୬୭୮୯"  # Odia
    "௦௧௨௩௪௫௬௭௮௯"  # Tamil
    "౦౧౨౩౪౫౬౭౮౯"  # Telugu
    "೦೧೨೩೪೫೬೭೮೯"  # Kannada
    "൦൧൨൩൪൫൬൭൮൯",  # Malayalam
    "0123456789" * 9,
)
_NUMBER_TOKEN_RE = re.compile(r"\d+(?:,\d+)*(?:\.\d+)?")


def uses_own_script(text: str, lang_code: str, min_ratio: float = 0.5) -> bool:
    """Verify at least ``min_ratio`` of letters/combining marks belong to ``lang_code``'s script."""
    norm = normalize_language_code(lang_code)
    ranges = _SCRIPT_RANGES[norm]
    total = 0
    matched = 0
    for ch in text:
        cat = unicodedata.category(ch)
        if not cat or cat[0] not in ("L", "M"):
            continue
        total += 1
        cp = ord(ch)
        if any(lo <= cp <= hi for lo, hi in ranges):
            matched += 1
    if total == 0:
        return False
    return (matched / total) >= min_ratio


def _extract_normalized_numbers(text: str) -> Counter[str]:
    normalized = unicodedata.normalize("NFKC", text).translate(_INDIC_DIGIT_TABLE)
    tokens: list[str] = []
    for raw in _NUMBER_TOKEN_RE.findall(normalized):
        compact = raw.replace(",", "")
        if "." in compact:
            int_part, frac_part = compact.split(".", 1)
            tokens.append(f"{int_part.lstrip('0') or '0'}.{frac_part}")
        else:
            tokens.append(compact.lstrip("0") or "0")
    return Counter(tokens)


def same_numbers(source: str, translated: str) -> bool:
    """Check that numeric tokens survive translation (normalizing Indic & fullwidth digits)."""
    return _extract_normalized_numbers(source) == _extract_normalized_numbers(translated)


def speaker_for_language(
    code: str | None,
    *,
    default_en_speaker: str | None = None,
    is_hinglish: bool = False,
) -> str:
    """Return the verified native female ``bulbul:v4-flash`` persona ID for ``code``."""
    norm = normalize_language_code(code)
    if is_hinglish and norm in ("hi-IN", "en-IN"):
        return HINGLISH_SPEAKER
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
    hinglish_hits = {match.lower() for match in _HINGLISH_RE.findall(text)}
    if len(hinglish_hits) >= 2:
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
