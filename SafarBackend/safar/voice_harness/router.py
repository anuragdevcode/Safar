"""Fast System-1 interaction gate using Sarvam ``sarvam-prism`` Decisions API."""

import re
from time import perf_counter
from typing import Any

import httpx

from .settings import voice_settings

DECISION_CRITERIA: dict[str, str] = {
    "CONTINUE_LISTENING": (
        "ONLY when the speaker literally trailed off mid-sentence or uttered purely a hesitation "
        'filler ("um", "uh", "hmm", "wait let me think", "I want to go to..."). NEVER pick this '
        "for greetings, complete questions, commands, or requests to continue/keep speaking "
        '(e.g. "continue please", "go on", "uh, hello").'
    ),
    "QUICK_REPLY": (
        'Any complete greeting (even starting with "uh"/"um"), small talk, quick clarification, '
        "simple question about the already-displayed trip snapshot, or request to continue/repeat "
        "something already discussed."
    ),
    "DELEGATE_DEEP_WORK": (
        "Any trip-planning action, live lookup, comparison, or UI update — even phrased as a question: "
        "planning or switching to any city/country worldwide, adding/removing stops, switching or "
        "sorting transport (bus/train/flight/cab) or stay (hostel/hotel/camp), checking/refreshing "
        "live fares/prices/weather/routes, adjusting days/budget/travellers/dates, comparing 2+ places, "
        "highlighting cards, navigating UI views (explore/map/tickets/stays/itinerary/journal), "
        "changing cover image, booking previews, or undoing a trip change."
    ),
}

_DANGLING_RE = re.compile(
    r"(\.\.\.|…|-|—)$|\b(um+|uh+|hmm+|er+|well|so|and|but|because|like|actually|wait|let me think)\s*$",
    re.IGNORECASE,
)
_SHORT_FILLER_RE = re.compile(r"^(um|uh|hmm|wait|so|well|haan|matlab)\b", re.IGNORECASE)
_DEEP_WORK_RE = re.compile(
    r"\b(plan|itinerary|compare|vs|versus|research|analyze|analyse|budget|calculate|breakdown|"
    r"schedule|flight|flights|hotel|hotels|train|trains|bus|buses|cab|cabs|stay|stays|ticket|"
    r"tickets|fare|fares|price|prices|cost|cheaper|cheapest|fastest|quickest|refresh|latest|"
    r"real[- ]?time|live|route|weather|multi-day|\d+[- ]day|trip to|go to|take me to|visit|"
    r"switch to|change to|move to|make that|explore|map|journal|undo|packing|"
    r"jana hai|jaana hai|chalna hai|ghumne|ghoomne|banao|dikhao|badlo|hatao|sasta|mausam)\b"
    r"|\bbook\s+(?:a|the|my|this|that|it|now|flight|flights|hotel|hotels|train|trains|bus|buses|cab|cabs|stay|stays|ticket|tickets)\b"
    r"|\bshow\s+(?:me\s+)?(?:the|my|a|all|some|cheapest|fastest|flights?|hotels?|trains?|buses|stays?|tickets?|map|route|itinerary|journal|budget|weather|options?|explore)\b"
    r"|\b(?:add|remove|open|sort|highlight|focus|zoom|pin|pick|choose|select|change|update|adjust|preview)\s+(?:a|the|my|this|that|it|stop|day|card|map|view|explore|tickets?|stays?|itinerary|journal|cover|cheapest|fastest|hotel|flight|train|bus|cab|booking|route|budget|travellers|days)\b"
    r"|\b(?:recommend|suggest|where should)\s+(?:we|i|a|some|the|hotels?|stays?|places?|destinations?|go|stay|visit|eat)\b"
    r"|\b\d+\s*(?:rupees?|rs\.?|inr|days?|nights?|friends?|travellers?)\b"
    r"|₹\s*\d"
    r"|(?:मौसम|होटल|टिकट|बस|ट्रेन|फ्लाइट|बजट|रुपये|जाना|बनाओ|दिखाओ|सस्ता|नक्शा|यात्रा"
    r"|আবহাওয়া|হোটেল|টিকিট|বাস|ট্রেন|ফ্লাইট|ভ্রমণ|মানচিত্র"
    r"|வானிலை|ஹோட்டல்|டிக்கெட்|பேருந்து|ரயில்|விமானம்|பயணம்|வரைபடம்"
    r"|వాతావరణం|హోటల్|టికెట్లు|బస్సు|రైలు|విమానం|ప్రయాణం|మ్యాప్"
    r"|હવામાન|હોટેલ|ટિકિટ|બસ|ટ્રેન|ફ્લાઇટ|પ્રવાસ|નકશો"
    r"|ಹವಾಮಾನ|ಹೋಟೆಲ್|ಟಿಕೆಟ್|ಬಸ್|ರೈಲು|ವಿಮಾನ|ಪ್ರವಾಸ|ನಕ್ಷೆ"
    r"|കാലാവസ്ഥ|ഹോട്ടൽ|ടിക്കറ്റ്|ബസ്|ട്രെയിൻ|വിമാനം|യാത്ര|മാപ്പ്"
    r"|हवामान|तिकिटे|हॉटेल्स|प्रवास"
    r"|ਮੌਸਮ|ਹੋਟਲ|ਟਿਕਟ|ਬੱਸ|ਟਰੇਨ|ਫਲਾਈਟ|ਯਾਤਰਾ|ਨਕਸ਼ਾ"
    r"|ପାଣିପାଗ|ହୋଟେଲ|ଟିକେଟ|ବସ୍|ଟ୍ରେନ୍|ବିମାନ|ଭ୍ରମଣ|ମାନଚିତ୍ର)",
    re.IGNORECASE,
)
_EXPLICIT_CONTINUE_OR_QUESTION_RE = re.compile(
    r"\?|\b(continue|keep going|go on|keep talking|speak|hello|hi|hey|please)\b",
    re.IGNORECASE,
)


def _normalize_probabilities(raw: dict[str, Any], winner: str) -> dict[str, float]:
    def read(key: str, fallback: float) -> float:
        value = raw.get(key)
        try:
            num = float(value) if value is not None else fallback
        except (TypeError, ValueError):
            num = fallback
        return max(0.01, num) if num >= 0 else fallback

    base = {
        "CONTINUE_LISTENING": read("CONTINUE_LISTENING", 0.05),
        "QUICK_REPLY": read("QUICK_REPLY", 0.05),
        "DELEGATE_DEEP_WORK": read("DELEGATE_DEEP_WORK", 0.05),
    }
    if winner not in base or raw.get(winner) is None:
        base[winner if winner in base else "QUICK_REPLY"] = 0.85
    total = sum(base.values())
    return {k: round(v / total, 3) for k, v in base.items()}


def mock_route_utterance(utterance: str, simulate_incomplete: bool = False) -> dict[str, Any]:
    """Deterministic local router used in mock mode and automated tests."""
    started = perf_counter()
    clean = utterance.strip()
    low = clean.lower()

    short_filler = len(clean.split()) <= 2 and bool(_SHORT_FILLER_RE.search(low))
    if simulate_incomplete or _DANGLING_RE.search(clean) or short_filler:
        decision = "CONTINUE_LISTENING"
        probs = {"CONTINUE_LISTENING": 0.86, "QUICK_REPLY": 0.11, "DELEGATE_DEEP_WORK": 0.03}
        reason = "Detected hesitation, filler, or incomplete clause; holding turn silently."
    elif _DEEP_WORK_RE.search(low):
        decision = "DELEGATE_DEEP_WORK"
        probs = {"CONTINUE_LISTENING": 0.04, "QUICK_REPLY": 0.12, "DELEGATE_DEEP_WORK": 0.84}
        reason = "Trip action or multi-step planning intent detected; delegating to Safar Agent."
    else:
        decision = "QUICK_REPLY"
        probs = {"CONTINUE_LISTENING": 0.06, "QUICK_REPLY": 0.85, "DELEGATE_DEEP_WORK": 0.09}
        reason = "Direct conversational turn suited for the fast voice loop."

    return {
        "decision": decision,
        "probabilities": probs,
        "reason": reason,
        "model": f"{voice_settings.router_model} (mock)",
        "latencyMs": round((perf_counter() - started) * 1000 + 18),
    }


async def route_utterance(
    utterance: str,
    context_summary: str,
    http: httpx.AsyncClient,
    simulate_incomplete: bool = False,
    state_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Classify an utterance into CONTINUE_LISTENING, QUICK_REPLY, or DELEGATE_DEEP_WORK."""
    if voice_settings.mock_mode or simulate_incomplete:
        return mock_route_utterance(utterance, simulate_incomplete=simulate_incomplete)

    started = perf_counter()
    router_state: dict[str, Any] = {
        "utterance": utterance,
        "recentContext": context_summary,
    }
    if state_context:
        router_state["activeView"] = state_context.get("view") or "explore"
        router_state["destination"] = state_context.get("destination") or "none"
        router_state["hasPendingConfirmation"] = bool(state_context.get("pendingConfirmation"))
        router_state["activeJobCount"] = int(state_context.get("activeJobCount") or 0)
        if state_context.get("transportMode"):
            router_state["transportMode"] = state_context["transportMode"]
        if state_context.get("stayStyle"):
            router_state["stayStyle"] = state_context["stayStyle"]
        if state_context.get("isOverBudget") is not None:
            router_state["isOverBudget"] = bool(state_context["isOverBudget"])
        if state_context.get("pricingStatus"):
            router_state["pricingStatus"] = state_context["pricingStatus"]
    resp = await http.post(
        "https://api.sarvam.ai/v2/systemone",
        headers={
            "Api-Subscription-Key": voice_settings.api_key,
            "Content-Type": "application/json",
        },
        json={
            "model": voice_settings.router_model,
            "state": router_state,
            "questions": {
                "gate": {
                    "type": "choice",
                    "instructions": (
                        "Classify how a live voice travel assistant should respond to the latest "
                        "user utterance."
                    ),
                    "criteria": DECISION_CRITERIA,
                }
            },
        },
        timeout=4.0,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"sarvam-prism returned HTTP {resp.status_code}")

    try:
        data = resp.json()
    except ValueError as exc:
        raise RuntimeError("sarvam-prism returned invalid JSON") from exc
    if not isinstance(data, dict):
        raise RuntimeError("sarvam-prism returned unexpected payload")
    answers = data.get("answers") or data.get("results") or data
    gate = answers.get("gate") if isinstance(answers, dict) else answers
    if not isinstance(gate, dict):
        gate = {}
    raw_choice = str(gate.get("choice") or gate.get("answer") or gate.get("decision") or "")
    decision = (
        raw_choice
        if raw_choice in ("CONTINUE_LISTENING", "QUICK_REPLY", "DELEGATE_DEEP_WORK")
        else "QUICK_REPLY"
    )
    raw_probs = gate.get("probabilities") or gate.get("scores") or {}
    probabilities = _normalize_probabilities(
        raw_probs if isinstance(raw_probs, dict) else {}, decision
    )
    reason = f"Classified by {voice_settings.router_model} Decisions API."

    # Guard against over-eager silence holds: never pause silently unless strongly unfinished,
    # and never hold questions or explicit requests to keep speaking.
    if decision == "CONTINUE_LISTENING" and (
        probabilities["CONTINUE_LISTENING"] < voice_settings.router_continue_threshold
        or _EXPLICIT_CONTINUE_OR_QUESTION_RE.search(utterance)
    ):
        decision = "QUICK_REPLY"
        reason = "Overrode low-confidence/question CONTINUE_LISTENING -> QUICK_REPLY."

    # Guarantee trip-mutating commands always delegate to the real Safar Agent.
    if decision == "QUICK_REPLY" and _DEEP_WORK_RE.search(utterance):
        decision = "DELEGATE_DEEP_WORK"
        reason = "Promoted trip-planning command to DELEGATE_DEEP_WORK for Safar Agent."

    return {
        "decision": decision,
        "probabilities": probabilities,
        "reason": reason,
        "model": voice_settings.router_model,
        "latencyMs": round((perf_counter() - started) * 1000),
    }
