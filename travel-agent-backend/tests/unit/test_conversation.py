"""Agent 2, Conversation: English text -> ParsedRequest with a FAKE LLM (no real API call here).

Places come from a fake gazetteer whose fuzzy scores are the ones the real seed gazetteer gave on
2026-11-16 (tests/integration/test_conversation_places.py checks the real one); the Redis draft
store is an in-memory fake. Covered: a full sentence, a missing destination -> question -> answer
merged, invented numbers dropped, typo / landmark / personal / unknown places, every LLM failure
fallback, the weights mapping, the evidence checks and the time rules, and the LLM client itself.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest

from app.agents.conversation import evidence, run
from app.agents.conversation.geocode import landmark_query
from app.agents.conversation.parser import (
    Extraction,
    Preferences,
    check,
    schema,
    simple_extraction,
    validate,
)
from app.agents.conversation.partial import PARTIAL_TTL_S, Draft, PartialStore, key
from app.agents.conversation.weights import HIGH_MIN, apply_preferences, choose_weights
from app.clients.llm_client import GeminiClient, LLMError, make_llm_client, parse_json_object
from app.core.config import Settings
from app.data.gazetteer import GazetteerHit
from app.schemas.common import DEFAULT_WEIGHTS, NIGHT_WEIGHTS, WEIGHT_KEYS, City, Weights
from app.schemas.request import PlanRequest, UserDefaults
from tests.otp_fakes import dt, ts

SETTINGS = Settings(_env_file=None)

# --------------------------------------------------------------------------- fakes

PLACES: dict[str, tuple[float, float, list[str]]] = {
    "Hinjewadi Phase 1": (18.5913, 73.7389, ["hinjawadi phase 1"]),
    "Hinjewadi Phase 2": (18.5857, 73.7012, []),
    "Hinjewadi Phase 3": (18.5880, 73.6880, []),
    "COEP": (18.5293, 73.8568, ["college of engineering pune"]),
    "Swargate": (18.5018, 73.8636, []),
    "Shreemant Dagdusheth Halwai Ganpati Temple": (18.5164, 73.8561, ["dagdusheth"]),
    "Pune Railway Station": (18.5289, 73.8744, ["pune station"]),
}
# the real gazetteer's fuzzy scores for these queries (seed data, 2026-11-16)
FUZZY: dict[str, list[tuple[str, float]]] = {
    "hinjewdi phase 1": [("Hinjewadi Phase 1", 0.75), ("Hinjewadi Phase 2", 0.62)],
    "hinjewdi": [("Hinjewadi Phase 1", 0.508), ("Hinjewadi Phase 2", 0.508),
                 ("Hinjewadi Phase 3", 0.508)],
    "swargte": [("Swargate", 0.585)],
    "my college": [("COEP", 0.649)],  # what a gazetteer would wrongly offer
}  # fmt: skip


def hit(name: str, score: float, exact: bool) -> GazetteerHit:
    lat, lon, _ = PLACES[name]
    return GazetteerHit(1, "pune", name, None, None, "place", lat, lon, exact, score, None)


class FakeGazetteer:
    def __init__(self) -> None:
        self.queries: list[str] = []

    async def __call__(
        self, query: str, city: City | None, lat: float | None, lon: float | None
    ) -> list[GazetteerHit]:
        self.queries.append(query)
        q = query.lower()
        for name, (_, _, aliases) in PLACES.items():
            if q == name.lower() or q in aliases:
                return [hit(name, 1.0, True)]
        return [hit(name, score, False) for name, score in FUZZY.get(q, [])]


class FakeLLM:
    """Answers in order: a dict, a function of the prompt, or an exception to raise."""

    model_version = "fake:llm"

    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.calls: list[dict[str, Any]] = []

    async def generate_json(
        self, *, system: str, prompt: str, schema: dict[str, Any], timeout_s: float
    ) -> dict[str, Any]:
        self.calls.append({"system": system, "prompt": prompt, "schema": schema,
                           "timeout_s": timeout_s})  # fmt: skip
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        if callable(answer):
            result: dict[str, Any] = answer(prompt)
            return result
        return dict(answer)


class FakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.ttl: dict[str, int | None] = {}

    async def get(self, name: str) -> str | None:
        return self.data.get(name)

    async def set(self, name: str, value: str, ex: int | None = None) -> bool:
        self.data[name], self.ttl[name] = value, ex
        return True

    async def delete(self, *names: str) -> int:
        return sum(self.data.pop(n, None) is not None for n in names)


class BrokenRedis(FakeRedis):
    async def get(self, name: str) -> str | None:
        raise ConnectionError("redis down")

    async def set(self, name: str, value: str, ex: int | None = None) -> bool:
        raise ConnectionError("redis down")


def said(
    origin: str | None = None,
    destination: str | None = None,
    *,
    origin_kind: str = "place",
    destination_kind: str = "place",
    arrive_by: str | None = None,
    arrive_day: str | None = None,
    depart_time: str | None = None,
    depart_in: int | None = None,
    max_cost: float | None = None,
    max_walk: float | None = None,
    confidence: float = 0.9,
    **preferences: str,
) -> dict[str, Any]:
    """An LLM answer in the schema's shape."""
    prefs = {k: preferences.get(k, "not_stated") for k in WEIGHT_KEYS}
    return {
        "origin": {"text": origin, "kind": origin_kind if origin else "none"},
        "destination": {"text": destination, "kind": destination_kind if destination else "none"},
        "depart": {"time": depart_time, "in_minutes": depart_in, "day": None},
        "arrive_by": {"time": arrive_by, "day": arrive_day},
        "max_cost_inr": max_cost,
        "max_walk_m": max_walk,
        "preferences": prefs,
        "confidence": confidence,
    }


def text_request(text: str, *, rid: str = "r_c1", now: str = "07:40", **extra: Any) -> PlanRequest:
    body: dict[str, Any] = {"request_id": rid, "input_type": "text", "text": text,
                            "now": ts(now), "language_hint": "en", **extra}  # fmt: skip
    return PlanRequest.model_validate(body)


async def parse(
    text: str,
    llm: Any,
    *,
    places: FakeGazetteer | None = None,
    redis: FakeRedis | None = None,
    defaults: UserDefaults | None = None,
    user_id: str | None = "u_1",
    **request: Any,
) -> Any:
    return await run(
        text_request(text, **request),
        settings=SETTINGS,
        llm=llm,
        search=places if places is not None else FakeGazetteer(),
        partials=PartialStore(redis) if redis is not None else None,
        user_defaults=defaults,
        user_id=user_id,
    )


FULL = "I have Rs 100, need to reach COEP by 9 AM from Hinjewadi Phase 1, don't want to walk much"

# --------------------------------------------------------------------------- full sentence


async def test_full_sentence_gives_a_complete_request() -> None:
    llm = FakeLLM(said("Hinjewadi Phase 1", "COEP", arrive_by="09:00", max_cost=100, walk="high"))
    redis = FakeRedis()
    result = await parse(FULL, llm, redis=redis)

    p = result.parsed
    assert not p.needs_clarification and result.warnings == [] and result.llm_used
    assert (p.origin.name, p.origin.lat) == ("Hinjewadi Phase 1", 18.5913)
    assert (p.destination.name, p.destination.lon) == ("COEP", 73.8568)
    assert p.depart_after == dt("07:40")
    c = p.constraints
    assert (c.max_cost_inr, c.arrive_by, c.min_p_on_time) == (100, dt("09:00"), 0.7)
    assert c.max_walk_m is None  # "don't want to walk much" is a wish, not a number
    weights = p.weights.as_dict()
    assert max(weights, key=weights.__getitem__) == "walk"
    assert sum(weights.values()) == pytest.approx(1.0)
    assert p.confidence == 0.9 and result.dropped == []
    # the LLM got the rules with the current time, the user's words and the schema
    [call] = llm.calls
    assert "2026-11-16 07:40 (Monday)" in call["system"] and FULL in call["prompt"]
    assert call["schema"] == schema() and call["timeout_s"] == SETTINGS.llm_timeout_ms / 1000
    assert redis.data == {}  # nothing to remember


async def test_an_unstated_origin_is_the_users_location() -> None:
    llm = FakeLLM(said(None, "Swargate", arrive_by="09:00"))
    result = await parse("need to reach Swargate by 9", llm,
                         user_location={"lat": 18.59, "lon": 73.74})  # fmt: skip
    p = result.parsed
    assert not p.needs_clarification
    assert (p.origin.name, p.origin.lat, p.origin.lon) == ("Current location", 18.59, 73.74)


# --------------------------------------------------------------------------- clarify and merge


async def test_missing_destination_asks_once_then_merges_the_answer() -> None:
    first = "Leaving from Hinjewadi Phase 1, I have Rs 100 and must reach by 9 am"
    combined = said("Hinjewadi Phase 1", "COEP", arrive_by="09:00", max_cost=100)
    llm = FakeLLM(said("Hinjewadi Phase 1", None, arrive_by="09:00", max_cost=100), combined)
    places, redis = FakeGazetteer(), FakeRedis()

    asked = await parse(first, llm, places=places, redis=redis)
    p = asked.parsed
    assert p.needs_clarification and p.clarification_question == "Where do you want to go?"
    assert p.origin is not None and p.origin.name == "Hinjewadi Phase 1" and p.destination is None
    assert p.confidence < 0.5
    draft = Draft.model_validate_json(redis.data[key("r_c1")])
    assert redis.ttl[key("r_c1")] == PARTIAL_TTL_S == 600
    assert draft.texts == [first] and draft.asking == "destination" and draft.user_id == "u_1"

    answered = await parse("COEP", llm, places=places, redis=redis)
    p = answered.parsed
    assert not p.needs_clarification
    assert (p.origin.name, p.destination.name) == ("Hinjewadi Phase 1", "COEP")
    assert (p.constraints.max_cost_inr, p.constraints.arrive_by) == (100, dt("09:00"))
    # the LLM saw the whole conversation; the origin was not searched again
    prompt = llm.calls[1]["prompt"]
    assert first in prompt and "Where do you want to go?" in prompt and prompt.endswith("COEP")
    assert places.queries == ["Hinjewadi Phase 1", "COEP"]
    assert redis.data == {}  # draft deleted once complete


async def test_the_answer_merges_even_when_the_llm_fails_on_it() -> None:
    first = "Leaving from Hinjewadi Phase 1, I have Rs 100 and must reach by 9 am"
    llm = FakeLLM(said("Hinjewadi Phase 1", None, arrive_by="09:00", max_cost=100),
                  LLMError("timeout", "slow"))  # fmt: skip
    redis = FakeRedis()
    await parse(first, llm, redis=redis)
    answered = await parse("COEP", llm, redis=redis)
    p = answered.parsed
    assert not p.needs_clarification and answered.warnings == ["llm_parse_failed"]
    assert p.destination.name == "COEP" and p.constraints.max_cost_inr == 100


async def test_both_places_missing_is_one_question() -> None:
    llm = FakeLLM(said(None, None, arrive_by="09:00"))
    result = await parse("I need to be there by 9", llm, redis=FakeRedis())
    assert result.parsed.clarification_question == (
        "Where are you going from and to? For example: from Hinjewadi to COEP."
    )


async def test_another_users_draft_is_not_merged() -> None:
    redis = FakeRedis()
    llm = FakeLLM(said("Hinjewadi Phase 1", None), said(None, "COEP"))
    await parse("from Hinjewadi Phase 1", llm, redis=redis, user_id="u_1")
    other = await parse("COEP", llm, redis=redis, user_id="u_2")
    assert other.parsed.needs_clarification  # u_2 has no origin
    assert other.parsed.clarification_question == "Where are you starting from?"


async def test_redis_down_still_asks_and_never_crashes() -> None:
    llm = FakeLLM(said("Hinjewadi Phase 1", None))
    result = await parse("from Hinjewadi Phase 1", llm, redis=BrokenRedis())
    assert result.parsed.needs_clarification


# --------------------------------------------------------------------------- never invent


async def test_invented_limits_are_dropped() -> None:
    text = "Take me from COEP to Swargate, I don't want to walk much"
    llm = FakeLLM(said("COEP", "Swargate", arrive_by="10:00", max_cost=150, max_walk=500,
                       walk="high", confidence=1.0))  # fmt: skip
    result = await parse(text, llm)
    c = result.parsed.constraints
    assert (c.max_cost_inr, c.arrive_by, c.max_walk_m, c.min_p_on_time) == (None,) * 4
    assert result.dropped == ["arrive_by", "max_cost_inr", "max_walk_m"]
    assert result.parsed.confidence == 0.9  # 1.0 x 0.9 for the dropped limits


async def test_the_budget_number_never_becomes_a_walking_limit() -> None:
    llm = FakeLLM(said("COEP", "Swargate", max_cost=100, max_walk=100))
    result = await parse("Rs 100, COEP to Swargate", llm)
    assert result.parsed.constraints.max_cost_inr == 100
    assert result.parsed.constraints.max_walk_m is None and result.dropped == ["max_walk_m"]


async def test_saved_walking_limit_is_kept_stated_one_wins() -> None:
    saved = UserDefaults(max_walk_m=800)
    unstated = await parse("COEP to Swargate", FakeLLM(said("COEP", "Swargate")), defaults=saved)
    assert unstated.parsed.constraints.max_walk_m == 800
    llm = FakeLLM(said("COEP", "Swargate", max_walk=1000))
    stated = await parse("COEP to Swargate, walk at most 1 km", llm, defaults=saved)
    assert stated.parsed.constraints.max_walk_m == 1000


def test_time_rules() -> None:
    def checked(text: str, now: str, **fields: Any) -> Any:
        return check(validate(said("A", "B", **fields)), [text], dt(now), SETTINGS)

    # a deadline already passed today means tomorrow
    assert checked("reach by 9", "22:00", arrive_by="09:00").constraints.arrive_by == (
        dt("09:00") + timedelta(days=1)
    )
    # "tomorrow" only counts when the user said it
    not_said = checked("by 9", "07:00", arrive_by="09:00", arrive_day="tomorrow")
    assert not_said.constraints.arrive_by == dt("09:00")
    said_it = checked("by 9 tomorrow", "07:00", arrive_by="09:00", arrive_day="tomorrow")
    assert said_it.constraints.arrive_by == dt("09:00") + timedelta(days=1)
    leave = checked("leave in 20 minutes", "07:40", depart_in=20)
    assert leave.depart_after == dt("08:00") and leave.dropped == []
    made_up = checked("COEP to Swargate", "07:40", depart_time="08:30")
    assert made_up.depart_after == dt("07:40") and made_up.dropped == ["depart_after"]
    assert checked("no deadline", "07:40").constraints.min_p_on_time is None


# --------------------------------------------------------------------------- places


async def test_typo_place_name_is_found() -> None:
    llm = FakeLLM(said("hinjewdi phase 1", "COEP"))
    result = await parse("from hinjewdi phase 1 to COEP", llm)
    assert result.parsed.origin.name == "Hinjewadi Phase 1"
    assert result.parsed.confidence == pytest.approx(0.9 * 0.75, abs=0.01)


async def test_typo_that_fits_several_places_asks_which() -> None:
    llm = FakeLLM(said("hinjewdi", "COEP"))
    result = await parse("hinjewdi to COEP", llm, redis=FakeRedis())
    assert result.parsed.clarification_question == (
        "Did you mean Hinjewadi Phase 1 or Hinjewadi Phase 2?"
    )


async def test_landmark_phrase_searches_the_landmark() -> None:
    places = FakeGazetteer()
    llm = FakeLLM(said("near Dagdusheth", "pune station", safety="high", cost="low"))
    result = await parse("safest way from near Dagdusheth to pune station, cost doesn't matter",
                         llm, places=places)  # fmt: skip
    assert places.queries == ["Dagdusheth", "pune station"]
    assert result.parsed.origin.name == "Shreemant Dagdusheth Halwai Ganpati Temple"
    assert result.parsed.destination.name == "Pune Railway Station"


async def test_personal_place_is_asked_about_not_guessed() -> None:
    places = FakeGazetteer()
    llm = FakeLLM(said("Swargate", "my college", destination_kind="personal",
                       arrive_by="09:00", max_cost=100))  # fmt: skip
    result = await parse("from Swargate to my college by 9, Rs 100", llm, places=places)
    assert result.parsed.clarification_question == (
        'Which place is "my college"? Please tell me its name or area.'
    )
    assert "my college" not in places.queries  # never sent to the gazetteer (it would say COEP)


async def test_unknown_place_asks_for_a_landmark() -> None:
    result = await parse("xyzzy to COEP", FakeLLM(said("xyzzy", "COEP")))
    assert result.parsed.clarification_question == (
        "I could not find xyzzy. Which area or landmark is it near?"
    )


async def test_a_broken_gazetteer_is_not_found_not_a_crash() -> None:
    async def broken(*args: Any) -> list[GazetteerHit]:
        raise ConnectionError("db down")

    result = await run(text_request("COEP to Swargate"), settings=SETTINGS,
                       llm=FakeLLM(said("COEP", "Swargate")), search=broken)  # fmt: skip
    assert result.parsed.needs_clarification


@pytest.mark.parametrize(
    ("text", "query"),
    [("near Dagdusheth", "Dagdusheth"), ("opposite COEP", "COEP"), ("in front of the Swargate",
     "Swargate"), ("next to FC Road", "FC Road"), ("Swargate", "Swargate"), ("near", "near")],
)  # fmt: skip
def test_landmark_words_are_dropped(text: str, query: str) -> None:
    assert landmark_query(text) == query


# --------------------------------------------------------------------------- LLM failure


@pytest.mark.parametrize(
    "failure",
    [LLMError("timeout", "slow"), LLMError("unavailable", "HTTP 503"),
     {"origin": "COEP", "destination": 5}],  # the wrong shape
    ids=["timeout", "http_error", "bad_shape"],
)  # fmt: skip
async def test_llm_failure_reads_from_x_to_y_without_it(failure: Any) -> None:
    result = await parse("from Hinjewadi Phase 1 to COEP", FakeLLM(failure))
    p = result.parsed
    assert result.warnings == ["llm_parse_failed"] and not result.llm_used
    assert not p.needs_clarification
    assert (p.origin.name, p.destination.name) == ("Hinjewadi Phase 1", "COEP")
    assert p.confidence == 0.5


async def test_llm_failure_with_no_places_asks_one_simple_question_then_works() -> None:
    redis = FakeRedis()
    sliders = Weights(time=0.1, cost=0.5, safety=0.1, crowd=0.1, walk=0.1, on_time=0.1)
    llm = FakeLLM(LLMError("timeout", "slow"), LLMError("timeout", "slow"))
    asked = await parse("college by 9, Rs 100", llm, redis=redis,
                        ui_overrides={"weights": sliders.model_dump()})  # fmt: skip
    p = asked.parsed
    assert p.needs_clarification and asked.warnings == ["llm_parse_failed"]
    assert p.clarification_question == (
        "Sorry, I did not understand. Please say it like: from Hinjewadi to COEP."
    )
    assert p.weights == sliders  # the sliders still apply
    answered = await parse("from Hinjewadi Phase 1 to COEP", llm, redis=redis)
    assert not answered.parsed.needs_clarification  # understood without the LLM


async def test_no_llm_configured_is_the_same_fallback() -> None:
    result = await parse("from Hinjewadi Phase 1 to COEP", None)
    assert result.warnings == ["llm_parse_failed"] and not result.parsed.needs_clarification


@pytest.mark.parametrize(
    ("text", "origin", "destination"),
    [("from Hinjewadi Phase 1 to COEP", "Hinjewadi Phase 1", "COEP"),
     ("I'm leaving from Hinjewadi Phase 1 to COEP by 9", "Hinjewadi Phase 1", "COEP"),
     ("from near Dagdusheth to pune station", "near Dagdusheth", "pune station"),
     ("need to reach COEP by 9", None, "COEP"), ("to Swargate", None, "Swargate"),
     ("I want to go to Swargate, Rs 50", None, "Swargate")],
)  # fmt: skip
def test_simple_extraction(text: str, origin: str | None, destination: str) -> None:
    found = simple_extraction(text)
    assert found is not None
    assert (found.origin.text, found.destination.text) == (origin, destination)


@pytest.mark.parametrize(
    "text",
    ["college by 9, Rs 100", "Safest way to my college, cost doesn't matter",
     "Hinjewadi Phase 1 to COEP by 9"],  # a bare "X to Y" is asked, not guessed
)  # fmt: skip
def test_simple_extraction_gives_up_without_a_clear_pattern(text: str) -> None:
    assert simple_extraction(text) is None


def test_simple_extraction_marks_places_only_the_user_knows() -> None:
    found = simple_extraction("from Swargate to my college")
    assert found is not None and found.destination.kind == "personal"
    assert simple_extraction("to home") is not None


async def test_personal_place_in_the_no_llm_reading_is_asked_not_searched() -> None:
    places = FakeGazetteer()
    result = await parse("from Swargate to my college", None, places=places)
    assert result.parsed.clarification_question == (
        'Which place is "my college"? Please tell me its name or area.'
    )
    assert places.queries == ["Swargate"]


async def test_same_start_and_destination_is_asked_not_planned() -> None:
    redis = FakeRedis()
    llm = FakeLLM(said("COEP", "College of Engineering Pune"))
    result = await parse("COEP to College of Engineering Pune", llm, redis=redis)
    p = result.parsed
    assert p.needs_clarification and p.destination is None and p.origin.name == "COEP"
    assert p.clarification_question == (
        "Your start and destination are both COEP. Where do you want to go?"
    )
    assert Draft.model_validate_json(redis.data[key("r_c1")]).asking == "destination"


# --------------------------------------------------------------------------- weights


def test_safest_cost_does_not_matter() -> None:
    w = apply_preferences(DEFAULT_WEIGHTS, Preferences(safety="high", cost="low")).as_dict()
    assert max(w, key=w.__getitem__) == "safety" and min(w, key=w.__getitem__) == "cost"
    assert w["safety"] == pytest.approx(0.45 / 1.14) and w["cost"] == pytest.approx(0.04 / 1.14)
    assert sum(w.values()) == pytest.approx(1.0)


def test_do_not_want_to_walk_much_raises_the_walk_weight() -> None:
    w = apply_preferences(DEFAULT_WEIGHTS, Preferences(walk="high"))
    assert w.walk > DEFAULT_WEIGHTS.walk and max(w.as_dict().values()) == w.walk


def test_unstated_wishes_keep_the_profile() -> None:
    none = Preferences()
    assert choose_weights(none, sliders=None, saved=None, night=False) == DEFAULT_WEIGHTS
    assert choose_weights(none, sliders=None, saved=None, night=True) == NIGHT_WEIGHTS
    saved = Weights(time=0.5, cost=0.1, safety=0.1, crowd=0.1, walk=0.1, on_time=0.1)
    assert choose_weights(none, sliders=None, saved=saved, night=True) == saved


def test_sliders_win_over_the_words() -> None:
    sliders = Weights(time=0.6, cost=0.1, safety=0.1, crowd=0.1, walk=0.05, on_time=0.05)
    got = choose_weights(Preferences(walk="high"), sliders=sliders, saved=None, night=False)
    assert got == sliders


def test_a_zero_saved_weight_still_rises_when_stressed() -> None:
    saved = Weights(time=0.4, cost=0.4, safety=0.2, crowd=0.0, walk=0.0, on_time=0.0)
    w = apply_preferences(saved, Preferences(crowd="high"))
    assert w.crowd == pytest.approx(HIGH_MIN / (1.0 + HIGH_MIN))


async def test_weights_follow_the_night_profile_after_sunset() -> None:
    result = await parse("COEP to Swargate", FakeLLM(said("COEP", "Swargate")), now="22:00")
    assert result.parsed.weights == NIGHT_WEIGHTS


async def test_saved_night_mode_picks_the_profile_for_typed_requests() -> None:
    def llm() -> Any:
        return FakeLLM(said("COEP", "Swargate"))

    on = await parse("COEP to Swargate", llm(), defaults=UserDefaults(night_mode="on"))
    assert on.parsed.weights == NIGHT_WEIGHTS  # 07:40, daylight
    off = UserDefaults(night_mode="off")
    late = await parse("COEP to Swargate", llm(), defaults=off, now="22:00")
    assert late.parsed.weights == DEFAULT_WEIGHTS
    switched = await parse("COEP to Swargate", llm(), defaults=off,
                           ui_overrides={"weights": None, "night_mode": True})  # fmt: skip
    assert switched.parsed.weights == NIGHT_WEIGHTS


# --------------------------------------------------------------------------- evidence


@pytest.mark.parametrize(
    ("check_fn", "text", "value", "found"),
    [
        ("money", "I have Rs 100, reach by 9", 100, True), ("money", "₹150 max", 150, True),
        ("money", "under 1,000 rupees", 1000, True), ("money", "a hundred rupees", 100, True),
        ("money", "two hundred and fifty rs", 250, True), ("money", "budget 80", 80, True),
        ("money", "reach by 9am", 9, False), ("money", "I have Rs 100", 150, False),
        ("money", "walk 500 m", 500, False), ("money", "college by 9 Rs 100", 100, True),
        ("clock", "college by 9 Rs 100", (9, 0), True),
        ("distance", "walk at most 500 m", 500, True), ("distance", "not more than 1 km", 1000,
         True), ("distance", "half a km", 500, True), ("distance", "1.5km max", 1500, True),
        ("distance", "Rs 100", 100, False), ("distance", "don't want to walk much", 500, False),
        ("clock", "reach by 9 AM", (9, 0), True), ("clock", "by 9", (21, 0), True),
        ("clock", "by 9 am", (21, 0), False), ("clock", "class at 8:45", (8, 45), True),
        ("clock", "class at 8:45", (8, 0), False), ("clock", "by nine", (9, 0), True),
        ("clock", "half past 8", (8, 30), True), ("clock", "quarter to 9", (8, 45), True),
        ("clock", "by noon", (12, 0), True), ("clock", "at 7:30 p.m.", (19, 30), True),
        ("clock", "I have Rs 100", (10, 0), False), ("clock", "by 10 o'clock", (10, 0), True),
        ("minutes", "in 20 minutes", 20, True), ("minutes", "after half an hour", 30, True),
        ("minutes", "in an hour", 60, True), ("minutes", "Rs 20", 20, False),
    ],
)  # fmt: skip
def test_evidence(check_fn: str, text: str, value: Any, found: bool) -> None:
    fns: dict[str, Callable[[], bool]] = {
        "money": lambda: evidence.has_money(text, value),
        "distance": lambda: evidence.has_distance_m(text, value),
        "clock": lambda: evidence.has_clock(text, *value),
        "minutes": lambda: evidence.has_minutes(text, value),
    }
    assert fns[check_fn]() is found


# --------------------------------------------------------------------------- parser and schema


def test_schema_and_model_agree() -> None:
    assert set(schema()["properties"]) == set(Extraction.model_fields)
    assert set(schema()["required"]) == set(Extraction.model_fields)


def test_validate_is_lenient_on_details_strict_on_shape() -> None:
    ex = validate({**said("my college", None, origin_kind="personal"),
                   "arrive_by": {"time": "25:99", "day": None}, "extra": 1})  # fmt: skip
    assert ex.arrive_by.time is None and ex.origin.kind == "personal"
    assert validate(said("A", "B", arrive_by="9:00")).arrive_by.time == "09:00"
    with pytest.raises(ValueError):
        validate({"origin": "COEP"})


async def test_partial_store_round_trip() -> None:
    redis = FakeRedis()
    store = PartialStore(redis)
    draft = Draft(texts=["hi"], question="Where?", asking="destination", user_id="u_1")
    assert await store.save("r_x", draft)
    assert await store.get("r_x", "u_1") == draft
    assert await store.get("r_x", "u_2") is None  # another user's request_id
    redis.data[key("r_x")] = "not json"
    assert await store.get("r_x", "u_1") is None
    assert not await PartialStore(BrokenRedis()).save("r_x", draft)  # logged, never raised


# --------------------------------------------------------------------------- LLM client


def test_parse_json_object() -> None:
    assert parse_json_object('```json\n{"a": 1}\n```') == {"a": 1}
    for bad in ("", "[1, 2]", "not json"):
        with pytest.raises(LLMError) as err:
            parse_json_object(bad)
        assert err.value.code == "bad_output"


class _FakeModels:
    def __init__(self, behaviour: Any) -> None:
        self.behaviour = behaviour
        self.configs: list[Any] = []

    async def generate_content(self, *, model: str, contents: str, config: Any) -> Any:
        import asyncio

        self.configs.append(config)
        if self.behaviour == "slow":
            await asyncio.sleep(1)
        if isinstance(self.behaviour, BaseException):
            raise self.behaviour
        return type("Response", (), {"text": json.dumps(self.behaviour)})()


def gemini(behaviour: Any, **cfg: Any) -> tuple[GeminiClient, _FakeModels]:
    models = _FakeModels(behaviour)
    client = type("Client", (), {"aio": type("Aio", (), {"models": models})()})()
    return GeminiClient(settings=Settings(_env_file=None, **cfg), client=client), models


async def test_gemini_client_asks_for_json_with_the_schema() -> None:
    client, models = gemini({"ok": True}, llm_model="m-1", llm_thinking_level="minimal")
    answer = await client.generate_json(system="s", prompt="p", schema={"type": "object"},
                                        timeout_s=1.0)  # fmt: skip
    assert answer == {"ok": True} and client.model_version == "gemini:m-1"
    config = models.configs[0]
    assert config.response_mime_type == "application/json"
    assert config.response_json_schema == {"type": "object"} and config.temperature == 0.0
    level = config.thinking_config.thinking_level
    assert str(getattr(level, "value", level)).lower() == "minimal"


async def test_gemini_client_errors_are_llm_errors() -> None:
    from google.genai import errors

    slow, _ = gemini("slow")
    with pytest.raises(LLMError) as err:
        await slow.generate_json(system="s", prompt="p", schema={}, timeout_s=0.05)
    assert err.value.code == "timeout"
    http, _ = gemini(errors.ClientError(400, {"error": {"message": "bad", "status": "X"}}))
    with pytest.raises(LLMError) as err:
        await http.generate_json(system="s", prompt="p", schema={}, timeout_s=1)
    assert err.value.code == "unavailable"
    network, _ = gemini(ConnectionError("no route to host"))
    with pytest.raises(LLMError) as err:
        await network.generate_json(system="s", prompt="p", schema={}, timeout_s=1)
    assert err.value.code == "unavailable"


def test_make_llm_client() -> None:
    assert make_llm_client(Settings(_env_file=None, llm_api_key="")) is None
    with pytest.raises(ValueError):
        make_llm_client(Settings(_env_file=None, llm_api_key="k", llm_provider="other"))
    with pytest.raises(LLMError):
        GeminiClient(settings=Settings(_env_file=None, llm_api_key=" "))
