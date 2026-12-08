"""Agent 2: Conversation and Constraint Agent.

Parses English, Hindi, Marathi, or mixed-language travel queries (and optional
voice ASR / LLM adapters) into a validated ParsedRequest:
- Distinguishes hard constraints (budget, deadline, max_walk_m, modes) from soft
  preference weights.
- Never invents coordinates, deadlines, budgets, or locations.
- Uses simulated geocoding across landmarks and stops (with fuzzy matching and
  ambiguity checks; never silently overrides an unresolved explicit origin).
- Supports switchable ASR and LLM JSON-schema adapters with safe deterministic
  fallbacks and clear warnings.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx

from app.sample_data import (
    IST,
    GeocodeResult,
    find_places_in_text,
    geocode_place,
    infer_city,
)
from app.schemas import (
    Constraints,
    ConversationInput,
    LanguageCode,
    LLMExtractedQuery,
    LocationPoint,
    ParsedRequest,
    TravelMode,
    Weights,
)

logger = logging.getLogger("travel_agent.conversation")

MARATHI_MARKERS = (
    "मला",
    "ते",
    "पाहिजे",
    "वाजेपर्यंत",
    "चालायचे",
    "जायचे",
    "कमी",
    "जास्त",
    "स्वस्त",
    "सुरक्षित",
    "गर्दी",
    "जवळ",
    "पासून",
    "फक्त",
    "नको",
    "चालणे",
    "चालेल",
    "mala",
    "jayche",
    "pahije",
    "vajeparyant",
    "chalayche",
)

HINDI_MARKERS = (
    "मुझे",
    "से",
    "तक",
    "बजे",
    "चलना",
    "जाना",
    "कम",
    "सस्ता",
    "भीड़",
    "चाहिए",
    "पास",
    "में",
    "जल्दी",
    "सिर्फ",
    "नहीं",
    "थोड़ा",
    "mujhe",
    "jana hai",
    "baje tak",
    "kam chalna",
    "sasta",
    "bheed",
)

MODE_SYNONYMS: dict[TravelMode, tuple[str, ...]] = {
    "bus": ("bus", "बस"),
    "metro": ("metro", "मेट्रो"),
    "train": ("train", "local", "ट्रेन", "लोकल"),
    "auto": ("auto", "rickshaw", "ऑटो", "रिक्षा", "रिक्शा"),
    "cab": ("cab", "taxi", "कॅब", "कैब", "टॅक्सी", "टैक्सी"),
}

CLARIFY_MESSAGES: dict[LanguageCode, dict[str, str]] = {
    "en": {
        "missing_both": "Where are you starting from and where do you want to go?",
        "missing_origin": "Where are you starting from?",
        "missing_dest": "Where would you like to go?",
        "unresolved_origin": "I could not find that starting place. Which landmark or stop are you starting from?",
        "unresolved_dest": "I could not find that destination. Which landmark or stop do you want to reach?",
        "ambiguous_place": "Multiple places match '{query}' ({options}). Which one do you mean?",
        "ambiguous_walk": "How far are you comfortable walking (for example, up to 500 m or 1000 m)?",
        "voice_unavailable": "Voice transcription is not configured offline; please enter your trip as text.",
    },
    "hi": {
        "missing_both": "आप कहाँ से शुरू कर रहे हैं और कहाँ जाना चाहते हैं?",
        "missing_origin": "आप कहाँ से यात्रा शुरू कर रहे हैं?",
        "missing_dest": "आपको कहाँ जाना है?",
        "unresolved_origin": "वह शुरुआती स्थान नहीं मिला। कृपया सही स्टॉप या लैंडमार्क बताएं।",
        "unresolved_dest": "वह गंतव्य स्थान नहीं मिला। आप किस स्टॉप या लैंडमार्क पर जाना चाहते हैं?",
        "ambiguous_place": "'{query}' से कई स्थान मिलते हैं ({options})। आपका मतलब किससे है?",
        "ambiguous_walk": "आप कितनी दूर पैदल चल सकते हैं (जैसे 500 m या 1000 m तक)?",
        "voice_unavailable": "ऑफ़लाइन मोड में वॉइस ट्रांसक्रिप्शन उपलब्ध नहीं है; कृपया अपना अनुरोध टेक्स्ट में भेजें।",
    },
    "mr": {
        "missing_both": "तुम्ही कुठून निघणार आहात आणि तुम्हाला कुठे जायचे आहे?",
        "missing_origin": "तुम्ही कुठून प्रवास सुरू करणार आहात?",
        "missing_dest": "तुम्हाला कुठे जायचे आहे?",
        "unresolved_origin": "सुरुवातीचे ठिकाण सापडले नाही. कृपया योग्य थांबा किंवा ठिकाण सांगा.",
        "unresolved_dest": "गंतव्य ठिकाण सापडले नाही. तुम्हाला कोणत्या थांब्यावर किंवा ठिकाणी जायचे आहे?",
        "ambiguous_place": "'{query}' साठी अनेक ठिकाणे आढळली ({options}). तुम्हाला नक्की कोणते ठिकाण हवे आहे?",
        "ambiguous_walk": "तुम्ही किती अंतर चालण्यास तयार आहात (उदा. 500 m किंवा 1000 m पर्यंत)?",
        "voice_unavailable": "ऑफलाइन मोडमध्ये व्हॉइस ट्रान्सक्रिप्शन उपलब्ध नाही; कृपया तुमचा प्रवास मजकुरात लिहा.",
    },
}


# ---------------------------------------------------------------------------
# Voice ASR Adapter / Stub (Task 4)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ASRResult:
    text: str | None
    language: LanguageCode
    is_stub: bool = True
    warning: str | None = None


class ASRClient:
    """Switchable Voice ASR client (HTTP service when configured, safe fallback offline)."""

    def __init__(
        self,
        asr_url: str | None = None,
        use_stub: bool | None = None,
        timeout_ms: int = 1000,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.asr_url = (asr_url if asr_url is not None else os.getenv("ASR_URL", "")).strip()
        if use_stub is not None:
            self.use_stub = use_stub
        else:
            raw_flag = os.getenv("USE_STUB_ASR", "true").strip().lower()
            self.use_stub = raw_flag in ("1", "true", "yes", "on") or not self.asr_url
        self.timeout_ms = timeout_ms
        self._http_client = http_client

    def transcribe(
        self,
        audio_url: str | None,
        language_hint: LanguageCode | None = "en",
    ) -> ASRResult:
        hint: LanguageCode = language_hint or "en"
        if self.use_stub or not self.asr_url:
            # Never pretend transcription succeeded when no real ASR service is configured
            return ASRResult(
                text=None,
                language=hint,
                is_stub=True,
                warning="asr_not_configured_fallback",
            )

        if not audio_url or not audio_url.strip():
            return ASRResult(
                text=None,
                language=hint,
                is_stub=True,
                warning="asr_missing_audio_url_fallback",
            )

        try:
            timeout_sec = max(0.1, self.timeout_ms / 1000.0)
            payload = {"audio_url": audio_url, "language_hint": hint}
            if self._http_client is not None:
                resp = self._http_client.post(self.asr_url, json=payload, timeout=timeout_sec)
            else:
                with httpx.Client(timeout=timeout_sec) as client:
                    resp = client.post(self.asr_url, json=payload)
            resp.raise_for_status()
            data = resp.json()
            transcript = str(data.get("text") or "").strip()
            lang_raw = data.get("language")
            detected_lang: LanguageCode = lang_raw if lang_raw in ("en", "hi", "mr") else hint
            if not transcript:
                raise ValueError("Empty transcript from ASR endpoint")
            return ASRResult(text=transcript, language=detected_lang, is_stub=False, warning=None)
        except Exception as exc:  # noqa: BLE001
            logger.warning("ASR endpoint failed (%s); falling back to text clarification", exc)
            return ASRResult(
                text=None,
                language=hint,
                is_stub=True,
                warning="asr_endpoint_failed_fallback",
            )


# ---------------------------------------------------------------------------
# Translation / Normalization & Optional LLM JSON-Schema Adapter (Task 5)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class NormalizedQuery:
    original_text: str
    normalized_text: str
    language: LanguageCode


def normalize_query(text: str, hint: LanguageCode | None = "en") -> NormalizedQuery:
    """Normalize Hindi/Marathi/mixed connectors for parsing while preserving place names."""
    lang = detect_language(text, hint)
    norm = " ".join(text.strip().split())
    # Map common multilingual budget/time connectors into readable hints without altering place names
    replacements = (
        ("रुपये में", "rs"),
        ("रुपयांत", "rs"),
        ("रुपये", "rs"),
        ("रुपया", "rs"),
        ("बजे तक", "baje tak"),
        ("वाजेपर्यंत", "vajeparyant"),
    )
    for src, dst in replacements:
        norm = norm.replace(src, dst)
    return NormalizedQuery(original_text=text, normalized_text=norm, language=lang)


class LLMParseClient:
    """Optional LLM JSON-schema parser with strict Pydantic validation and fallback."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout_ms: int = 1200,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.api_key = (api_key if api_key is not None else os.getenv("LLM_API_KEY", "")).strip()
        self.base_url = (base_url or os.getenv("LLM_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
        self.model = model or os.getenv("LLM_MODEL", "gpt-4o-mini")
        self.timeout_ms = timeout_ms
        self._http_client = http_client

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key) or self._http_client is not None

    def extract(self, normalized: NormalizedQuery, now: datetime) -> tuple[LLMExtractedQuery | None, list[str]]:
        if not self.is_configured:
            return None, []

        schema = LLMExtractedQuery.model_json_schema()
        system_prompt = (
            "Extract travel origin_text, destination_text, times, hard constraints, and soft preference weights "
            "strictly matching the JSON schema. Never invent coordinates, budgets, deadlines, or locations."
        )
        payload = {
            "model": self.model,
            "temperature": 0,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "parsed_travel_query", "schema": schema},
            },
            "messages": [
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "text": normalized.original_text,
                            "normalized_text": normalized.normalized_text,
                            "language": normalized.language,
                            "now": now.isoformat(),
                        }
                    ),
                },
            ],
        }
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        url = f"{self.base_url}/chat/completions"
        timeout_sec = max(0.1, self.timeout_ms / 1000.0)

        try:
            if self._http_client is not None:
                resp = self._http_client.post(url, json=payload, headers=headers, timeout=timeout_sec)
            else:
                with httpx.Client(timeout=timeout_sec) as client:
                    resp = client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            body = resp.json()

            # Support direct JSON object or OpenAI-style chat completions envelope
            if "choices" in body:
                content = body["choices"][0]["message"]["content"]
                raw_json = json.loads(content) if isinstance(content, str) else content
            else:
                raw_json = body

            parsed_llm = LLMExtractedQuery.model_validate(raw_json)
            return parsed_llm, []
        except Exception as exc:  # noqa: BLE001
            logger.warning("LLM parser failed (%s); falling back to deterministic parser", exc)
            return None, ["llm_parse_fallback_deterministic"]


# ---------------------------------------------------------------------------
# Deterministic Parsing Helpers
# ---------------------------------------------------------------------------


def detect_language(text: str, hint: LanguageCode | None = "en") -> LanguageCode:
    lowered = text.lower()
    mr_score = sum(1 for marker in MARATHI_MARKERS if marker in lowered)
    hi_score = sum(1 for marker in HINDI_MARKERS if marker in lowered)
    if mr_score > hi_score:
        return "mr"
    if hi_score > mr_score:
        return "hi"
    if mr_score > 0 and hint in ("mr", "hi"):
        return hint
    return hint or "en"


def _extract_budget_inr(text: str) -> float | None:
    patterns = (
        r"(?:rs\.?|inr|₹)\s*(\d+(?:\.\d+)?)",
        r"(\d+(?:\.\d+)?)\s*(?:rs\.?|rupees|inr|रुपये|रुपया|rs\b)",
        r"(?:budget|under|max|within|बजट)\s*(?:of|is|:)?\s*(?:rs\.?|₹)?\s*(\d+(?:\.\d+)?)",
    )
    lowered = text.lower()
    for pat in patterns:
        match = re.search(pat, lowered)
        if match:
            return float(match.group(1))
    return None


def _parse_clock_time(hour: int, minute: int, meridiem: str | None, reference: datetime) -> datetime:
    if meridiem:
        m = meridiem.lower()
        if m == "pm" and hour < 12:
            hour += 12
        elif m == "am" and hour == 12:
            hour = 0
    candidate = reference.replace(hour=hour % 24, minute=minute, second=0, microsecond=0)
    if meridiem is None and candidate < reference - timedelta(hours=1) and hour <= 11:
        pm_candidate = candidate.replace(hour=hour + 12)
        if pm_candidate >= reference:
            return pm_candidate
    return candidate


def _extract_deadline(text: str, now: datetime) -> datetime | None:
    lowered = text.lower()
    patterns = (
        r"(?:by|before|till|until|reach by)\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?",
        r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*(?:बजे\s*तक|तक|वाजेपर्यंत|पर्यंत|baje\s*tak|vajeparyant)",
    )
    for pat in patterns:
        match = re.search(pat, lowered)
        if match:
            hr = int(match.group(1))
            mn = int(match.group(2) or 0)
            mer = match.group(3)
            if 0 <= hr <= 23 and 0 <= mn <= 59:
                return _parse_clock_time(hr, mn, mer, now)
    return None


def _extract_depart_after(text: str, now: datetime) -> datetime:
    lowered = text.lower()
    # Match explicit time phrases ("depart at 8", "leave at 8:15 am", "after 9 am", "from 8 am")
    match = re.search(
        r"(?:after|depart at|leave at)\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b|"
        r"\bfrom\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b",
        lowered,
    )
    if match:
        hr_str = match.group(1) or match.group(4)
        mn_str = match.group(2) or match.group(5)
        mer = match.group(3) or match.group(6)
        if hr_str is not None:
            hr = int(hr_str)
            mn = int(mn_str or 0)
            if 0 <= hr <= 23 and 0 <= mn <= 59:
                return _parse_clock_time(hr, mn, mer, now)
    return now


def _extract_max_walk_m(text: str, default_walk_m: int) -> tuple[int | None, bool, bool]:
    """Return (max_walk_m, user_wants_low_walk, walking_ambiguous)."""
    lowered = text.lower()
    explicit = re.search(
        r"(?:walk|walking|चालणे|चलना)\s*(?:under|max|less than|up to|<)?\s*(\d{2,4})\s*(?:m|meter|meters|मीटर)",
        lowered,
    )
    if not explicit:
        explicit = re.search(r"(\d{2,4})\s*(?:m|meter|meters|मीटर)\s*(?:walk|max)", lowered)
    if explicit:
        return int(explicit.group(1)), True, False

    low_walk_phrases = (
        "don't want to walk",
        "dont want to walk",
        "less walk",
        "minimal walk",
        "no walk",
        "not walk much",
        "कम चलना",
        "ज्यादा नहीं चलना",
        "जास्त चालायचे नाही",
        "कमी चालणे",
        "kam chalna",
        "jast chalayche nahi",
    )
    if any(phrase in lowered for phrase in low_walk_phrases):
        return min(default_walk_m, 500), True, False

    ambiguous_walk_phrases = (
        "maybe walk",
        "walk maybe",
        "walking ok",
        "depends on walk",
        "some walking",
        "a little walk",
        "थोड़ा चलना ठीक",
        "चालणे चालेल का",
        "walk?",
    )
    if any(phrase in lowered for phrase in ambiguous_walk_phrases):
        return default_walk_m, False, True

    return default_walk_m, False, False


def _extract_modes_allowed(text: str) -> list[TravelMode]:
    lowered = text.lower()
    all_modes: list[TravelMode] = ["bus", "metro", "train", "auto", "cab"]

    # Exclusion checks in English, Hindi, and Marathi
    excluded: set[TravelMode] = set()
    for mode, synonyms in MODE_SYNONYMS.items():
        for syn in synonyms:
            if (
                f"no {syn}" in lowered
                or f"avoid {syn}" in lowered
                or f"without {syn}" in lowered
                or f"बिना {syn}" in lowered
                or f"{syn} नहीं" in lowered
                or f"{syn} नको" in lowered
            ):
                excluded.add(mode)
    if excluded:
        remaining = [m for m in all_modes if m not in excluded]
        return remaining or all_modes

    # Explicit "only" checks in English, Hindi, and Marathi
    if any(tok in lowered for tok in ("only", "सिर्फ", "केवल", "फक्त")):
        chosen = [
            mode
            for mode in all_modes
            if any(syn in lowered for syn in MODE_SYNONYMS[mode])
        ]
        if chosen:
            return chosen

    return all_modes


def _extract_weights(text: str, base_weights: Weights, low_walk: bool) -> Weights:
    lowered = text.lower()
    w = base_weights.model_dump()

    if low_walk:
        w["walk"] = max(w["walk"], 0.30)
    if any(k in lowered for k in ("safest", "safe", "safety", "सुरक्षित", "surakshit")):
        w["safety"] = max(w["safety"], 0.35)
    if any(k in lowered for k in ("don't care about cost", "cost doesn't matter", "any cost")):
        w["cost"] = 0.05
    elif any(k in lowered for k in ("cheap", "cheapest", "budget", "सस्ता", "स्वस्त", "sasta", "swasta")):
        w["cost"] = max(w["cost"], 0.35)
    if any(k in lowered for k in ("fast", "fastest", "quick", "urgent", "जल्दी", "लवकर")):
        w["time"] = max(w["time"], 0.35)
        w["on_time"] = max(w["on_time"], 0.20)
    if any(k in lowered for k in ("less crowd", "no crowd", "seat", "comfort", "कम भीड़", "कमी गर्दी")):
        w["crowd"] = max(w["crowd"], 0.30)

    return Weights(**w)


@dataclass
class EndpointResolution:
    origin: LocationPoint | None = None
    destination: LocationPoint | None = None
    issue_code: str | None = None
    issue_query: str | None = None
    ambiguous_options: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


def _point_from_geocode(res: GeocodeResult) -> LocationPoint | None:
    if res.status == "resolved" and res.place is not None:
        return LocationPoint(
            name=res.place.name,
            lat=res.place.lat,
            lon=res.place.lon,
            stop_id=res.place.stop_id,
        )
    return None


def _parse_llm_time(val: str, now: datetime) -> datetime | None:
    text = val.strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text)
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=IST)
    except ValueError:
        pass
    m = re.match(r"^(\d{1,2})(?::(\d{2}))?\s*(am|pm)?$", text, flags=re.IGNORECASE)
    if m:
        hr, mn, mer = int(m.group(1)), int(m.group(2) or 0), m.group(3)
        if 0 <= hr <= 23 and 0 <= mn <= 59:
            return _parse_clock_time(hr, mn, mer, now)
    return _extract_deadline(text, now)


NON_ORIGIN_BOILERPLATE = frozenset(
    {"take me", "me", "want", "i want", "need", "i need", "go", "going", "travel", "get", "reach", "please"}
)


def _resolve_endpoints(
    text: str,
    user_location: LocationPoint | None,
    llm_origin_text: str | None = None,
    llm_dest_text: str | None = None,
) -> EndpointResolution:
    city_hint = (
        infer_city(user_location)  # type: ignore[arg-type]
        if user_location and user_location.lat is not None and user_location.lon is not None
        else None
    )

    # 0. If LLM already extracted explicit origin/destination strings, geocode them strictly
    if llm_origin_text or llm_dest_text:
        o_pt: LocationPoint | None = None
        d_pt: LocationPoint | None = None
        o_city = city_hint
        if llm_origin_text:
            o_res = geocode_place(llm_origin_text, city_hint=city_hint)
            if o_res.status == "ambiguous":
                return EndpointResolution(
                    issue_code="ambiguous_place",
                    issue_query=llm_origin_text,
                    ambiguous_options=tuple(c.name for c in o_res.candidates),
                )
            if o_res.status == "unresolved":
                return EndpointResolution(issue_code="unresolved_origin", issue_query=llm_origin_text)
            o_pt = _point_from_geocode(o_res)
            o_city = o_res.place.city if o_res.place else city_hint
        elif user_location is not None:
            o_pt = user_location

        if llm_dest_text:
            d_res = geocode_place(llm_dest_text, city_hint=o_city)
            if d_res.status == "ambiguous":
                return EndpointResolution(
                    origin=o_pt,
                    issue_code="ambiguous_place",
                    issue_query=llm_dest_text,
                    ambiguous_options=tuple(c.name for c in d_res.candidates),
                )
            if d_res.status == "unresolved":
                return EndpointResolution(origin=o_pt, issue_code="unresolved_dest", issue_query=llm_dest_text)
            d_pt = _point_from_geocode(d_res)

        if o_pt and d_pt:
            return EndpointResolution(origin=o_pt, destination=d_pt, warnings=("geocoding_is_simulated",))

    # 1. Directional patterns: "from X to Y", "X to Y", "X se Y", "X से Y", "X ते Y", "X पासून Y पर्यंत"
    dir_patterns = (
        r"(?:from|पासून|से)\s+(.+?)\s+(?:to|तक|ते|पर्यंत)\s+([a-zA-Z0-9\u0900-\u097F&\-\s]+?)(?:,|\.|\bby\b|\bbefore\b|\bunder\b|\band\b|\bwith\b|\bin\b|\bमे\b|\bमें\b|$)",
        r"([a-zA-Z0-9\u0900-\u097F&\-\s]{2,45}?)\s+(?:to|se|से|ते|पासून)\s+([a-zA-Z0-9\u0900-\u097F&\-\s]{2,45}?)(?:,|\.|\bby\b|\bbefore\b|\bunder\b|\band\b|\bwith\b|\bin\b|\bमे\b|\bमें\b|$)",
    )
    for pat in dir_patterns:
        match = re.search(pat, text, flags=re.IGNORECASE)
        if not match:
            continue
        raw_o = match.group(1).strip()
        raw_d = match.group(2).strip()
        # Clean trailing connector verbs from raw destination if needed
        raw_d = re.sub(
            r"\s+(?:jana hai|jayche ahe|जायचे आहे|जाना है|पहुंचना है|पोहोचायचे आहे)$",
            "",
            raw_d,
            flags=re.IGNORECASE,
        ).strip()
        raw_o = re.sub(r"^(?:i want to go|take me|go|मला|मुझे)\s+", "", raw_o, flags=re.IGNORECASE).strip()
        if raw_o.lower() in NON_ORIGIN_BOILERPLATE or not raw_o:
            continue

        o_res = geocode_place(raw_o, city_hint=city_hint)
        if o_res.status == "ambiguous":
            return EndpointResolution(
                issue_code="ambiguous_place",
                issue_query=raw_o,
                ambiguous_options=tuple(c.name for c in o_res.candidates),
            )
        if o_res.status == "unresolved":
            # Critical Task 1 fix: do NOT silently replace unresolved explicit origin with user_location!
            return EndpointResolution(issue_code="unresolved_origin", issue_query=raw_o)

        o_city = o_res.place.city if o_res.place else city_hint
        d_res = geocode_place(raw_d, city_hint=o_city)
        if d_res.status == "ambiguous":
            return EndpointResolution(
                origin=_point_from_geocode(o_res),
                issue_code="ambiguous_place",
                issue_query=raw_d,
                ambiguous_options=tuple(c.name for c in d_res.candidates),
            )
        if d_res.status == "unresolved":
            # Only treat as unresolved destination if raw_d looks like a place phrase (not empty)
            return EndpointResolution(
                origin=_point_from_geocode(o_res),
                issue_code="unresolved_dest",
                issue_query=raw_d,
            )

        o_pt = _point_from_geocode(o_res)
        d_pt = _point_from_geocode(d_res)
        if o_pt and d_pt and o_pt.name != d_pt.name:
            return EndpointResolution(origin=o_pt, destination=d_pt, warnings=("geocoding_is_simulated",))

    # 2. Check explicit single-origin phrases ("from X", "X से", "X पासून") with no destination
    single_origin_match = re.search(
        r"(?:^|\s)(?:from)\s+([a-zA-Z0-9\u0900-\u097F&\-\s]{2,40})$|"
        r"([a-zA-Z0-9\u0900-\u097F&\-\s]{2,40}?)\s*(?:से|पासून)(?:\s+(?:जाना|जायचे|निघायचे|bus|बस).*)?$",
        text.strip(),
        flags=re.IGNORECASE,
    )
    if single_origin_match:
        raw_single = (single_origin_match.group(1) or single_origin_match.group(2) or "").strip()
        if raw_single:
            s_res = geocode_place(raw_single, city_hint=city_hint)
            if s_res.status == "ambiguous":
                return EndpointResolution(
                    issue_code="ambiguous_place",
                    issue_query=raw_single,
                    ambiguous_options=tuple(c.name for c in s_res.candidates),
                )
            if s_res.status == "unresolved":
                return EndpointResolution(issue_code="unresolved_origin", issue_query=raw_single)
            return EndpointResolution(origin=_point_from_geocode(s_res), destination=None)

    # 3. Check explicit single-destination phrases ("to <unknown>", "reach <unknown>") when destination is unknown
    single_dest_match = re.search(
        r"(?:take me to|go to|reach|travel to)\s+([a-zA-Z0-9\u0900-\u097F&\-\s]{2,40})$",
        text.strip(),
        flags=re.IGNORECASE,
    )
    if single_dest_match:
        raw_dest = single_dest_match.group(1).strip()
        d_res = geocode_place(raw_dest, city_hint=city_hint)
        if d_res.status == "ambiguous":
            return EndpointResolution(
                origin=user_location,
                issue_code="ambiguous_place",
                issue_query=raw_dest,
                ambiguous_options=tuple(c.name for c in d_res.candidates),
            )
        if d_res.status == "unresolved":
            return EndpointResolution(origin=user_location, issue_code="unresolved_dest", issue_query=raw_dest)

    # 4. Ordered landmark/stop occurrences in free text
    matches = find_places_in_text(text, city_hint=city_hint)
    unique_places = []
    seen_names: set[str] = set()
    for _, pm in matches:
        if pm.name not in seen_names:
            seen_names.add(pm.name)
            unique_places.append(pm)

    if len(unique_places) >= 2:
        o_pm, d_pm = unique_places[0], unique_places[1]
        return EndpointResolution(
            origin=LocationPoint(name=o_pm.name, lat=o_pm.lat, lon=o_pm.lon, stop_id=o_pm.stop_id),
            destination=LocationPoint(name=d_pm.name, lat=d_pm.lat, lon=d_pm.lon, stop_id=d_pm.stop_id),
            warnings=("geocoding_is_simulated",),
        )

    if len(unique_places) == 1:
        only_pm = unique_places[0]
        only_point = LocationPoint(
            name=only_pm.name, lat=only_pm.lat, lon=only_pm.lon, stop_id=only_pm.stop_id
        )
        # If explicit origin phrasing was used with this place, keep it as origin
        lowered = text.lower()
        if re.search(rf"(?:from|पासून|से)\s+{re.escape(only_pm.name.lower())}", lowered) or re.search(
            rf"{re.escape(only_pm.name.lower())}\s*(?:से|पासून)", lowered
        ):
            return EndpointResolution(origin=only_point, destination=None)
        if user_location is not None:
            return EndpointResolution(origin=user_location, destination=only_point, warnings=("geocoding_is_simulated",))
        return EndpointResolution(origin=None, destination=only_point)

    return EndpointResolution(origin=user_location, destination=None)


# ---------------------------------------------------------------------------
# Agent 2 Entry Points
# ---------------------------------------------------------------------------


def run_with_warnings(
    payload: ConversationInput | dict,
    asr_client: ASRClient | None = None,
    llm_client: LLMParseClient | None = None,
) -> tuple[ParsedRequest, list[str]]:
    """Parse text/voice query into ParsedRequest and return any adapter warnings."""
    req = payload if isinstance(payload, ConversationInput) else ConversationInput.model_validate(payload)
    now = req.now if req.now.tzinfo is not None else req.now.replace(tzinfo=IST)
    warnings: list[str] = []

    text = (req.text or "").strip()
    lang: LanguageCode = detect_language(text, req.language_hint) if text else (req.language_hint or "en")

    # Step 1: Voice ASR if input_type == "voice" and no text transcript was provided
    if req.input_type == "voice" and not text:
        asr = asr_client or ASRClient()
        asr_res = asr.transcribe(req.audio_url, language_hint=lang)
        if asr_res.warning:
            warnings.append(asr_res.warning)
        if not asr_res.text:
            return (
                ParsedRequest(
                    request_id=req.request_id,
                    language=asr_res.language,
                    origin=LocationPoint(
                        name="Current Location",
                        lat=req.user_location.lat,
                        lon=req.user_location.lon,
                    )
                    if req.user_location
                    else None,
                    destination=None,
                    depart_after=now,
                    needs_clarification=True,
                    clarification_question=CLARIFY_MESSAGES[asr_res.language]["voice_unavailable"],
                    confidence=0.2,
                ),
                warnings,
            )
        text = asr_res.text.strip()
        lang = asr_res.language

    # Step 2: Normalize/translate connectors while preserving place names
    normalized = normalize_query(text, hint=lang)
    lang = normalized.language

    # Step 3: Optional LLM JSON-schema parsing (falls back to deterministic parser on failure)
    llm = llm_client or LLMParseClient()
    llm_extracted: LLMExtractedQuery | None = None
    if llm.is_configured and text:
        llm_extracted, llm_warns = llm.extract(normalized, now=now)
        warnings.extend(llm_warns)

    user_loc_point = (
        LocationPoint(name="Current Location", lat=req.user_location.lat, lon=req.user_location.lon)
        if req.user_location
        else None
    )

    # Step 4: Resolve origin & destination via simulated gazetteer/geocoder
    ep = _resolve_endpoints(
        normalized.original_text,
        user_loc_point,
        llm_origin_text=llm_extracted.origin_text if llm_extracted else None,
        llm_dest_text=llm_extracted.destination_text if llm_extracted else None,
    )
    for w in ep.warnings:
        if w not in warnings:
            warnings.append(w)

    if ep.issue_code == "ambiguous_place":
        options_str = ", ".join(ep.ambiguous_options)
        q = CLARIFY_MESSAGES[lang]["ambiguous_place"].format(
            query=ep.issue_query or "",
            options=options_str,
        )
        return (
            ParsedRequest(
                request_id=req.request_id,
                language=lang,
                origin=ep.origin,
                destination=ep.destination,
                depart_after=now,
                needs_clarification=True,
                clarification_question=q,
                confidence=0.45,
            ),
            warnings,
        )

    if ep.origin is None or ep.destination is None:
        if ep.issue_code in ("unresolved_origin", "unresolved_dest"):
            q_key = ep.issue_code
        elif ep.origin is None and ep.destination is None:
            q_key = "missing_both"
        elif ep.origin is None:
            q_key = "missing_origin"
        else:
            q_key = "missing_dest"
        return (
            ParsedRequest(
                request_id=req.request_id,
                language=lang,
                origin=ep.origin,
                destination=ep.destination,
                depart_after=now,
                needs_clarification=True,
                clarification_question=CLARIFY_MESSAGES[lang][q_key],
                confidence=0.4,
            ),
            warnings,
        )

    # Step 5: Extract hard constraints & soft preference weights (deterministic fallback + optional LLM)
    max_cost_inr = (
        llm_extracted.max_cost_inr
        if llm_extracted and llm_extracted.max_cost_inr is not None
        else _extract_budget_inr(normalized.normalized_text)
    )
    arrive_by = (
        _parse_llm_time(llm_extracted.arrive_by_text, now)
        if llm_extracted and llm_extracted.arrive_by_text
        else _extract_deadline(normalized.normalized_text, now)
    )
    depart_after = (
        (_parse_llm_time(llm_extracted.depart_time_text, now) or now)
        if llm_extracted and llm_extracted.depart_time_text
        else _extract_depart_after(normalized.original_text, now)
    )

    det_walk_m, low_walk, walk_ambiguous = _extract_max_walk_m(
        normalized.original_text,
        req.user_defaults.max_walk_m,
    )
    if llm_extracted and llm_extracted.max_walk_m is not None:
        max_walk_m: int | None = llm_extracted.max_walk_m
        low_walk = max_walk_m <= 500
        walk_ambiguous = False
    elif llm_extracted and llm_extracted.walking_ambiguous:
        max_walk_m = det_walk_m
        walk_ambiguous = True
    else:
        max_walk_m = det_walk_m

    if walk_ambiguous:
        return (
            ParsedRequest(
                request_id=req.request_id,
                language=lang,
                origin=ep.origin,
                destination=ep.destination,
                depart_after=depart_after,
                constraints=Constraints(
                    max_cost_inr=max_cost_inr,
                    arrive_by=arrive_by,
                    max_walk_m=max_walk_m,
                    modes_allowed=_extract_modes_allowed(normalized.original_text),
                ),
                needs_clarification=True,
                clarification_question=CLARIFY_MESSAGES[lang]["ambiguous_walk"],
                confidence=0.6,
            ),
            warnings,
        )

    modes_allowed = (
        llm_extracted.modes_allowed
        if llm_extracted and llm_extracted.modes_allowed
        else _extract_modes_allowed(normalized.original_text)
    )

    base_weights = req.user_defaults.weights or Weights()
    if llm_extracted and llm_extracted.preferences:
        merged = base_weights.model_dump()
        for k, v in llm_extracted.preferences.items():
            if k in merged and isinstance(v, int | float) and v >= 0:
                merged[k] = float(v)
        weights = Weights(**merged)
    else:
        weights = _extract_weights(normalized.original_text, base_weights, low_walk=low_walk)

    confidence = (
        llm_extracted.confidence
        if llm_extracted is not None
        else (0.92 if (ep.origin.lat is not None and ep.destination.lat is not None) else 0.75)
    )

    return (
        ParsedRequest(
            request_id=req.request_id,
            language=lang,
            origin=ep.origin,
            destination=ep.destination,
            depart_after=depart_after,
            constraints=Constraints(
                max_cost_inr=max_cost_inr,
                arrive_by=arrive_by,
                max_walk_m=max_walk_m,
                modes_allowed=modes_allowed,
            ),
            weights=weights,
            needs_clarification=False,
            clarification_question=None,
            confidence=confidence,
        ),
        warnings,
    )


def run(
    payload: ConversationInput | dict,
    asr_client: ASRClient | None = None,
    llm_client: LLMParseClient | None = None,
) -> ParsedRequest:
    """Agent 2 single entry point: parse user query into a structured ParsedRequest."""
    parsed, _ = run_with_warnings(payload, asr_client=asr_client, llm_client=llm_client)
    return parsed
