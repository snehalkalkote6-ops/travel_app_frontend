"""Place names -> coordinates (Backend Guide section 9, Agent 2 step 4; Document 2 Agent 2 step 4).

resolve(mention, role, ...) -> Resolved: a Place, or ONE question to ask instead.

    kind current_location  the user's location (PlanRequest.user_location); none -> ask
    kind personal          "home", "my college": only the user knows -> ask which place it is
    kind none              not mentioned: the origin defaults to the user's location when known
                           (they are where they start); otherwise ask
    kind place             1. landmark words are dropped: "near Dagdusheth" -> "Dagdusheth"
                              (also next to, opposite, behind, in front of, close to, beside,
                              around); the place then is the landmark itself
                           2. gazetteer (data/gazetteer.search: exact, trigram, aliases, Hindi
                              and Marathi names), in the user's city, nearer places first:
                              - an exact name or alias match wins;
                              - two plausible matches (score >= MIN_CANDIDATE) closer than
                                MARGIN and more than SAME_PLACE_M apart -> "Did you mean A or
                                B?", even when neither is good enough on its own;
                              - else the best fuzzy match if it is good enough (score >=
                                MIN_SCORE): it is clearly ahead of the next one, or the same spot
                           3. the outside geocoder, only when enabled (GEOCODER_ENABLED)
                           4. nothing -> "I could not find X. Which area is it near?"
MIN_SCORE and MARGIN come from the seed gazetteer (2026-11-16): typos score 0.58-0.75
("swargte" 0.585, "hinjewdi phase 1" 0.75 vs 0.62 for Phase 2); "hinjewdi" alone ties Phase 1,
2 and 3 at 0.508 and must be asked; "my college" scores 0.649 on Fergusson College, which is why
personal places never reach the gazetteer.

quality (for the parse confidence): exact or current location 1.0, fuzzy = its score, geocoder
GEOCODER_QUALITY. A failing gazetteer (database down) counts as "no match" (logged), never as an
error.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.conversation.parser import PlaceMention
from app.clients.geocoder_client import GeocodeResult
from app.data import gazetteer
from app.data.gazetteer import GazetteerHit
from app.schemas.common import City, Coordinates, Language, Place
from app.utils.geo import haversine_m

log = logging.getLogger(__name__)

Role = Literal["origin", "destination"]

MIN_SCORE = 0.55
MIN_CANDIDATE = 0.45
MARGIN = 0.08
SAME_PLACE_M = 300.0
GEOCODER_QUALITY = 0.75
SEARCH_LIMIT = 5
CURRENT_LOCATION = "Current location"

LANDMARK = re.compile(
    r"^(?:near(?:by)?|next\s+to|opposite(?:\s+to)?|opp\.?|behind|in\s+front\s+of|close\s+to|"
    r"beside|around|at)\s+(?:the\s+)?",
    re.I,
)

PlaceSearch = Callable[
    [str, City | None, float | None, float | None], Awaitable[list[GazetteerHit]]
]
Geocode = Callable[[str, City | None], Awaitable[list[GeocodeResult]]]


@dataclass(frozen=True)
class Question:
    key: str  # an i18n key, clarify.*
    values: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Resolved:
    place: Place | None
    quality: float = 0.0
    question: Question | None = None
    source: str = ""  # gazetteer, geocoder, current_location


def landmark_query(text: str) -> str:
    """ "near Dagdusheth" -> "Dagdusheth"; text without landmark words is unchanged."""
    stripped = LANDMARK.sub("", text.strip())
    return stripped or text.strip()


def gazetteer_search(sessions: async_sessionmaker[AsyncSession]) -> PlaceSearch:
    """The real PlaceSearch: one short session per lookup."""

    async def search(
        query: str, city: City | None, lat: float | None, lon: float | None
    ) -> list[GazetteerHit]:
        async with sessions() as session:
            return await gazetteer.search(
                session, query, city=city, lat=lat, lon=lon, limit=SEARCH_LIMIT
            )

    return search


def _pick(
    hits: Sequence[GazetteerHit], lang: Language | str
) -> tuple[GazetteerHit | None, Question | None]:
    """The hit to use, or the question when two fit equally well; (None, None) = no match."""
    if not hits:
        return None, None
    exact = next((h for h in hits if h.exact), None)
    if exact is not None:
        return exact, None
    top = hits[0]
    if top.score < MIN_CANDIDATE:
        return None, None
    second = hits[1] if len(hits) > 1 else None
    if (
        second is not None
        and top.score - second.score < MARGIN
        and haversine_m(top.lat, top.lon, second.lat, second.lon) > SAME_PLACE_M
    ):
        values = {"a": top.name(lang), "b": second.name(lang)}
        return None, Question("clarify.place_ambiguous", values)
    if top.score >= MIN_SCORE:
        return top, None
    return None, None


async def resolve(
    mention: PlaceMention,
    role: Role,
    *,
    search: PlaceSearch | None,
    geocode: Geocode | None = None,
    city: City | None = None,
    near: Coordinates | None = None,
    user_location: Coordinates | None = None,
    lang: Language | str = Language.en,
) -> Resolved:
    need = Question(f"clarify.need_{role}")
    if mention.kind == "current_location" or (mention.kind == "none" and role == "origin"):
        if user_location is not None:
            here = Place(name=CURRENT_LOCATION, lat=user_location.lat, lon=user_location.lon)
            return Resolved(here, 1.0, source="current_location")
        return Resolved(None, question=need)
    if mention.kind == "none" or mention.text is None:
        return Resolved(None, question=need)
    if mention.kind == "personal":
        return Resolved(None, question=Question("clarify.personal_place", {"place": mention.text}))

    query = landmark_query(mention.text)
    hits: list[GazetteerHit] = []
    if search is not None:
        try:
            hits = await search(query, city, near.lat if near else None, near.lon if near else None)
        except Exception as exc:  # noqa: BLE001 - a broken gazetteer means "not found"
            # the place text itself stays out of the log (privacy, STATUS R2): only its length
            log.warning("conversation: gazetteer search failed (%d chars): %s", len(query), exc)
    chosen, question = _pick(hits, lang)
    if chosen is not None:
        place = Place(name=chosen.name(lang), lat=chosen.lat, lon=chosen.lon)
        return Resolved(place, 1.0 if chosen.exact else min(1.0, chosen.score), source="gazetteer")
    if question is not None:
        return Resolved(None, question=question)

    if geocode is not None:
        try:
            results = await geocode(query, city)
        except Exception as exc:  # noqa: BLE001
            log.warning("conversation: geocoder failed (%d chars): %s", len(query), exc)
            results = []
        if results:
            first = results[0]
            if len(results) >= 2:
                second = results[1]
                first_head = first.name.split(",")[0].strip().lower()
                second_head = second.name.split(",")[0].strip().lower()
                q_norm = query.lower()
                first_tokens = {w.strip() for w in first.name.lower().replace(",", " ").split() if len(w) >= 4}
                second_tokens = {w.strip() for w in second.name.lower().replace(",", " ").split() if len(w) >= 4}
                first_only_matched = any(tok in q_norm and tok not in second_tokens for tok in first_tokens)
                dist_m = haversine_m(first.lat, first.lon, second.lat, second.lon)
                if dist_m > 3000.0 and first_head != second_head and not first_only_matched:
                    return Resolved(
                        None,
                        question=Question(
                            "clarify.place_ambiguous", {"a": first.name, "b": second.name}
                        ),
                    )
            place = Place(name=first.name, lat=first.lat, lon=first.lon)
            return Resolved(place, GEOCODER_QUALITY, source="geocoder")
    return Resolved(None, question=Question("clarify.place_not_found", {"place": mention.text}))
