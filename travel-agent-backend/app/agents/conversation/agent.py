"""Agent 2, Conversation and constraint: typed English text -> ParsedRequest (Backend Guide 9).

    result = await run(plan_request, llm=..., search=..., partials=..., user_defaults=...)
    result.parsed      ParsedRequest (complete, or needs_clarification with ONE question)
    result.warnings    llm_parse_failed when the LLM failed or is not configured

Input: typed text, or what the orchestrator's listen node made of the input first (steps 1-2 of
the guide: asr.py turns voice into text, translate.py turns Devanagari text into English with the
place names kept). This module starts at the parse; tts.py speaks the final explanation.

1. Draft: a reply to an earlier question (same request_id) loads the partial parse from Redis
   (partial.py) and the conversation so far.
2. Parse: the LLM reads the message (or the conversation) with prompts/parse_request.md and
   answers in the JSON schema; parser.validate checks the shape. On ANY LLM failure (timeout, HTTP
   error, bad JSON, wrong shape, no key) -> warning llm_parse_failed and, instead:
     the draft's last parse plus this answer, or
     the no-LLM reading of "from X to Y" / "X to Y" / "to Y" (parser.simple_extraction), or
     one simple question ("say it like: from Hinjewadi to COEP"), whose answer the no-LLM
     reading understands even while the LLM is down.
   Sliders (ui_overrides.weights) always apply, whatever happened to the parse.
3. The answer fills what was asked: if the parse still lacks the place the question was about
   (or repeats the unclear words), the answer's own words are used as that place.
4. Places (geocode.py): gazetteer, then the geocoder if enabled, else a question. Places already
   resolved in the draft are kept when the user did not change them. An unstated origin is the
   user's location when the app sent one.
5. Hard limits (parser.check): only numbers and times found in the user's own words survive;
   max_walk_m may come from saved preferences; min_p_on_time only with arrive_by.
6. Weights (weights.py): sliders, else saved / night / day profile plus the stated wishes.
7. Missing or unclear place -> needs_clarification with ONE question (both places missing -> one
   question asking for both; start and destination the same spot -> ask for the destination);
   the draft is saved for 10 minutes. Complete -> the draft is deleted.

confidence = the LLM's own confidence (0.5 for the no-LLM reading) x the weakest place match
(exact 1.0, fuzzy = its score, geocoder 0.75; 0.5 when a place is missing) x 0.9 when a limit was
dropped as invented x 0.5 when a question is asked; rounded to 2 decimals.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime

from pydantic import ValidationError

from app.agents.conversation.geocode import (
    SAME_PLACE_M,
    Geocode,
    PlaceSearch,
    Question,
    Resolved,
    Role,
    resolve,
)
from app.agents.conversation.parser import (
    Extraction,
    PlaceMention,
    check,
    schema,
    simple_extraction,
    system_prompt,
    user_prompt,
    validate,
)
from app.agents.conversation.partial import Asking, Draft, PartialStore, ResolvedPlace
from app.agents.conversation.weights import choose_weights
from app.agents.scoring.aggregate import night_mode
from app.clients.llm_client import LLMClient, LLMError
from app.core.config import Settings, get_settings
from app.schemas.common import IST, City, Constraints, Coordinates, Language, Weights
from app.schemas.request import ParsedRequest, PlanRequest, UserDefaults
from app.utils.geo import city_for_point, haversine_m
from app.utils.i18n import t

log = logging.getLogger(__name__)

LLM_PARSE_FAILED = "llm_parse_failed"
NO_LLM_CONFIDENCE = 0.5
MISSING_PLACE_QUALITY = 0.5
DROPPED_FACTOR = 0.9
QUESTION_FACTOR = 0.5


@dataclass
class ConversationResult:
    parsed: ParsedRequest
    warnings: list[str] = field(default_factory=list)
    llm_used: bool = False  # the LLM's answer was used
    llm_ms: int | None = None
    dropped: list[str] = field(default_factory=list)  # limits removed as never stated
    question_key: str | None = None  # the i18n key of the question asked, if any


def _norm(text: str | None) -> str:
    return " ".join((text or "").lower().split())


def _city(point: Coordinates | None) -> City | None:
    return city_for_point(point.lat, point.lon) if point is not None else None


def _clip(confidence: float) -> float:
    return round(min(1.0, max(0.0, confidence)), 2)


async def _parse(
    llm: LLMClient | None,
    texts: list[str],
    question: str | None,
    now: datetime,
    city: City,
    timeout_s: float,
) -> tuple[Extraction | None, int | None]:
    """The LLM's extraction, or None on any failure (logged); and how long the call took."""
    if llm is None:
        log.info("conversation: no LLM configured")
        return None, None
    started = time.perf_counter()
    try:
        data = await llm.generate_json(
            system=system_prompt(now, city.value),
            prompt=user_prompt(texts, question),
            schema=schema(),
            timeout_s=timeout_s,
        )
        return validate(data), int((time.perf_counter() - started) * 1000)
    except LLMError as exc:
        log.warning("conversation: LLM failed (%s)", exc)
    except ValidationError as exc:
        log.warning("conversation: LLM answer has the wrong shape: %s", exc.errors()[:3])
    return None, int((time.perf_counter() - started) * 1000)


def _answer_fills(ex: Extraction, draft: Draft, answer: str) -> Extraction:
    """Step 3: the place the question was about comes from the answer if the parse lacks it."""
    if draft.asking == "both":
        found = simple_extraction(answer)
        if found is not None:
            for role in ("origin", "destination"):
                new: PlaceMention = getattr(found, role)
                if getattr(ex, role).kind in ("none", "personal") and new.kind == "place":
                    setattr(ex, role, new)
        elif ex.destination.kind in ("none", "personal"):
            ex.destination = PlaceMention(text=answer, kind="place")  # a bare "COEP"
        return ex
    role = draft.asking
    mention: PlaceMention = getattr(ex, role)
    previous = ((draft.extraction or {}).get(role) or {}).get("text")
    unchanged = mention.text is not None and _norm(mention.text) == _norm(previous)
    if mention.kind in ("none", "personal") or unchanged:
        setattr(ex, role, PlaceMention(text=answer, kind="place"))
    return ex


async def _place(
    mention: PlaceMention,
    role: Role,
    kept: ResolvedPlace | None,
    *,
    search: PlaceSearch | None,
    geocode: Geocode | None,
    city: City | None,
    near: Coordinates | None,
    user_location: Coordinates | None,
    lang: Language,
) -> Resolved:
    """A place already resolved in the draft is kept when the user did not change it."""
    if kept is not None and (mention.kind == "none" or _norm(mention.text) == _norm(kept.text)):
        return Resolved(kept.place, 1.0, source="draft")
    return await resolve(
        mention, role, search=search, geocode=geocode, city=city, near=near,
        user_location=user_location, lang=lang,
    )  # fmt: skip


def _kept(mention: PlaceMention, resolved: Resolved) -> ResolvedPlace | None:
    if resolved.place is None:
        return None
    return ResolvedPlace(text=mention.text, place=resolved.place)


def _question(origin: Resolved, destination: Resolved) -> tuple[Question | None, Asking]:
    """ONE question: about the origin first; both places simply missing -> one for both."""
    o, d = origin.question, destination.question
    if (
        o is not None
        and d is not None
        and o.key == "clarify.need_origin"
        and d.key == "clarify.need_destination"
    ):
        return Question("clarify.need_both"), "both"
    if o is not None:
        return o, "origin"
    if d is not None:
        return d, "destination"
    return None, "both"


@dataclass
class _Ask:
    """Everything a clarify answer carries and the draft keeps."""

    question: Question
    asking: Asking
    texts: list[str]
    extraction: Extraction | None
    origin: ResolvedPlace | None
    destination: ResolvedPlace | None
    weights: Weights
    depart_after: datetime
    constraints: Constraints
    confidence: float


async def _ask(
    request: PlanRequest,
    ask: _Ask,
    lang: Language,
    partials: PartialStore | None,
    user_id: str | None,
) -> ParsedRequest:
    asked = t(lang, ask.question.key, **ask.question.values)
    if partials is not None:
        await partials.save(
            request.request_id,
            Draft(
                texts=ask.texts,
                question=asked,
                asking=ask.asking,
                extraction=ask.extraction.model_dump() if ask.extraction is not None else None,
                origin=ask.origin,
                destination=ask.destination,
                user_id=user_id,
            ),
        )
    log.info("conversation asks (%s): %s", ask.question.key, asked)
    return ParsedRequest(
        request_id=request.request_id,
        language=lang,
        origin=ask.origin.place if ask.origin is not None else None,
        destination=ask.destination.place if ask.destination is not None else None,
        depart_after=ask.depart_after,
        constraints=ask.constraints,
        weights=ask.weights,
        needs_clarification=True,
        clarification_question=asked,
        confidence=_clip(ask.confidence),
    )


async def run(
    request: PlanRequest,
    *,
    settings: Settings | None = None,
    llm: LLMClient | None = None,
    search: PlaceSearch | None = None,
    geocode: Geocode | None = None,
    partials: PartialStore | None = None,
    user_defaults: UserDefaults | None = None,
    user_id: str | None = None,
    llm_timeout_s: float | None = None,
) -> ConversationResult:
    cfg = settings or get_settings()
    lang = request.language_hint or Language.en
    now = request.now.astimezone(IST)
    text = (request.text or "").strip()
    here = request.user_location
    home_city = _city(here)
    timeout_s = llm_timeout_s if llm_timeout_s is not None else cfg.llm_timeout_ms / 1000
    defaults = user_defaults or UserDefaults()
    warnings: list[str] = []

    # 1. draft
    draft = await partials.get(request.request_id, user_id) if partials is not None else None
    texts = [*draft.texts, text] if draft is not None else [text]

    # 2. parse
    extraction, llm_ms = await _parse(
        llm, texts, draft.question if draft else None, now, home_city or City.pune, timeout_s
    )
    llm_used = extraction is not None
    if extraction is None:
        warnings.append(LLM_PARSE_FAILED)
        if draft is not None and draft.extraction is not None:
            extraction = Extraction.model_validate(draft.extraction)
        else:
            extraction = simple_extraction(text)

    def done(parsed: ParsedRequest, dropped: list[str], key: str | None) -> ConversationResult:
        return ConversationResult(parsed, warnings, llm_used, llm_ms, dropped, key)

    if extraction is None:  # nothing usable at all: one simple question; sliders still apply
        night = night_mode(
            home_city or City.pune, now, request.ui_overrides.night_mode, defaults.night_mode
        )
        weights = choose_weights(
            Extraction().preferences,
            sliders=request.ui_overrides.weights,
            saved=defaults.weights,
            night=night,
        )
        ask = _Ask(Question("clarify.llm_failed"), "both", texts, None, None, None, weights,
                   now, Constraints(), 0.0)  # fmt: skip
        return done(await _ask(request, ask, lang, partials, user_id), [], ask.question.key)

    # 3. the answer fills what was asked
    if draft is not None:
        extraction = _answer_fills(extraction, draft, text)

    # 4. places
    origin = await _place(
        extraction.origin, "origin", draft.origin if draft else None,
        search=search, geocode=geocode, city=home_city, near=here, user_location=here, lang=lang,
    )  # fmt: skip
    destination = await _place(
        extraction.destination, "destination", draft.destination if draft else None,
        search=search, geocode=geocode, city=_city(origin.place) or home_city,
        near=origin.place or here, user_location=here, lang=lang,
    )  # fmt: skip

    # 5. limits, 6. weights
    checked = check(extraction, texts, now, cfg, defaults.max_walk_m)
    if checked.dropped:
        log.warning("conversation: dropped limits the user never stated: %s", checked.dropped)
    night_city = _city(origin.place) or home_city or City.pune
    weights = choose_weights(
        extraction.preferences,
        sliders=request.ui_overrides.weights,
        saved=defaults.weights,
        night=night_mode(
            night_city, checked.depart_after, request.ui_overrides.night_mode, defaults.night_mode
        ),
    )
    base = extraction.confidence if llm_used else NO_LLM_CONFIDENCE
    quality = min(
        r.quality if r.place is not None else MISSING_PLACE_QUALITY for r in (origin, destination)
    )
    confidence = base * quality * (DROPPED_FACTOR if checked.dropped else 1.0)

    # 7. one question, or the complete request
    question, asking = _question(origin, destination)
    if question is None and origin.place is not None and destination.place is not None:
        apart = haversine_m(
            origin.place.lat, origin.place.lon, destination.place.lat, destination.place.lon
        )
        if apart < SAME_PLACE_M:  # a trip to where you already are: ask, never plan it
            question = Question("clarify.same_place", {"place": destination.place.name})
            asking = "destination"
            destination = Resolved(None)
    if question is not None:
        ask = _Ask(
            question, asking, texts, extraction,
            _kept(extraction.origin, origin), _kept(extraction.destination, destination),
            weights, checked.depart_after, checked.constraints, confidence * QUESTION_FACTOR,
        )  # fmt: skip
        parsed = await _ask(request, ask, lang, partials, user_id)
        return done(parsed, checked.dropped, question.key)

    if partials is not None and draft is not None:
        await partials.delete(request.request_id)
    if origin.place is None or destination.place is None:  # _question guarantees both
        raise RuntimeError("conversation: a place is missing without a question")
    parsed = ParsedRequest(
        request_id=request.request_id,
        language=lang,
        origin=origin.place,
        destination=destination.place,
        depart_after=checked.depart_after,
        constraints=checked.constraints,
        weights=weights,
        confidence=_clip(confidence),
    )
    log.info(
        "conversation parsed llm=%s llm_ms=%s origin=%s (%s) destination=%s (%s) dropped=%s "
        "confidence=%.2f",
        llm_used, llm_ms, origin.place.name, origin.source, destination.place.name,
        destination.source, checked.dropped, parsed.confidence,
    )  # fmt: skip
    return done(parsed, checked.dropped, None)
