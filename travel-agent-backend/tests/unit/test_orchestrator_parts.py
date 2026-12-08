"""Orchestrator parts without the graph: node wrapper, reducers, the shared scoring budget, the
form -> ParsedRequest rules, the polyline encoder and the display enrichment (O3)."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx
import pytest

from app.agents.orchestrator.deps import Deps
from app.agents.orchestrator.display import (
    DisplayData,
    StopInfo,
    encode_polyline,
    enrich,
    ids_in,
    journey_points,
)
from app.agents.orchestrator.form import parsed_from_form
from app.agents.orchestrator.state import OrchestratorState, add_warnings, merge_timings
from app.agents.orchestrator.timing import (
    MIN_STEP_S,
    NODE_WARNING_CODES,
    Budgets,
    NodeSpec,
    finish_scoring_timeout,
    guarded,
)
from app.clients.model_client import ModelClient
from app.clients.routing_client import RoutingClient
from app.core.config import Settings
from app.schemas.common import (
    DEFAULT_WEIGHTS,
    KNOWN_WARNING_CODES,
    NIGHT_WEIGHTS,
    Weights,
)
from app.schemas.journey import Journey
from app.schemas.request import PlanRequest, UserDefaults
from tests.otp_fakes import HINJEWADI, SWARGATE, bus_journey, dt, ts

# --------------------------------------------------------------------------- reducers


def test_warnings_are_appended_in_order_without_repeats() -> None:
    assert add_warnings(["a", "b"], ["b", "c", "a", "d"]) == ["a", "b", "c", "d"]


def test_timings_are_merged() -> None:
    assert merge_timings({"a": 1}, {"b": 2}) == {"a": 1, "b": 2}


def test_node_codes_are_new_codes() -> None:
    assert not set(NODE_WARNING_CODES) & set(KNOWN_WARNING_CODES)


# --------------------------------------------------------------------------- node wrapper


def mk_deps(budgets: Budgets | None = None) -> Deps:
    mock = httpx.MockTransport(lambda r: httpx.Response(503))
    return Deps(
        settings=Settings(),
        otp=RoutingClient(base_url="http://otp.test", transport=mock),
        models=ModelClient(settings=Settings(), transport=mock),
        budgets=budgets or Budgets(),
    )


def mk_state(deadline_in_s: float = 60.0, **extra: Any) -> OrchestratorState:
    state: dict[str, Any] = {
        "deadline": time.perf_counter() + deadline_in_s,
        "timings": {},
        "warnings": [],
    }
    state.update(extra)
    return state  # type: ignore[return-value]


def spec(optional: bool = False, timeout_s: float = 1.0) -> NodeSpec:
    return NodeSpec("demo", lambda state, budgets: timeout_s, "demo_fallback", optional=optional)


async def fallback(state: Any, deps: Any, exc: BaseException | None) -> dict[str, Any]:
    return {"value": "fallback", "cause": type(exc).__name__ if exc else None}


def call(node: Any, state: OrchestratorState, deps: Deps) -> dict[str, Any]:
    result: dict[str, Any] = asyncio.run(node(state, {"configurable": {"deps": deps}}))
    return result


def test_success_keeps_the_update_and_records_the_time() -> None:
    async def body(state: Any, deps: Any) -> dict[str, Any]:
        return {"value": "ok", "warnings": ["crowd_is_estimate"]}

    out = call(guarded(spec(), body, fallback), mk_state(), mk_deps())
    assert out["value"] == "ok"
    assert out["warnings"] == ["crowd_is_estimate"]  # the body's own codes, no fallback code
    assert set(out["timings"]) == {"demo"}


def test_an_exception_applies_the_fallback_and_its_warning() -> None:
    async def body(state: Any, deps: Any) -> dict[str, Any]:
        raise KeyError("boom")

    out = call(guarded(spec(), body, fallback), mk_state(), mk_deps())
    assert out["value"] == "fallback" and out["cause"] == "KeyError"
    assert out["warnings"] == ["demo_fallback"]


def test_a_timeout_applies_the_fallback() -> None:
    async def body(state: Any, deps: Any) -> dict[str, Any]:
        await asyncio.sleep(5)
        return {"value": "late"}

    started = time.perf_counter()
    out = call(guarded(spec(timeout_s=0.05), body, fallback), mk_state(), mk_deps())
    assert time.perf_counter() - started < 2
    assert out["value"] == "fallback" and out["cause"] == "TimeoutError"
    assert "demo_fallback" in out["warnings"]


def test_a_failing_fallback_leaves_the_state_alone_but_still_warns() -> None:
    async def body(state: Any, deps: Any) -> dict[str, Any]:
        raise RuntimeError("body")

    async def bad_fallback(state: Any, deps: Any, exc: BaseException | None) -> dict[str, Any]:
        raise RuntimeError("fallback")

    out = call(guarded(spec(), body, bad_fallback), mk_state(), mk_deps())
    assert "value" not in out
    assert out["warnings"] == ["demo_fallback"] and "demo" in out["timings"]


def test_optional_node_past_the_deadline_is_skipped() -> None:
    ran: list[bool] = []

    async def body(state: Any, deps: Any) -> dict[str, Any]:
        ran.append(True)
        return {"value": "ok"}

    out = call(guarded(spec(optional=True), body, fallback), mk_state(-0.1), mk_deps())
    assert ran == []
    assert out["value"] == "fallback" and out["cause"] is None
    assert out["warnings"] == ["demo_fallback"]


def test_optional_node_never_runs_past_the_deadline() -> None:
    async def body(state: Any, deps: Any) -> dict[str, Any]:
        await asyncio.sleep(5)
        return {"value": "late"}

    started = time.perf_counter()
    out = call(guarded(spec(optional=True, timeout_s=10), body, fallback), mk_state(0.05),
               mk_deps())  # fmt: skip
    assert time.perf_counter() - started < 2
    assert out["value"] == "fallback"


def test_required_node_runs_even_after_the_deadline() -> None:
    async def body(state: Any, deps: Any) -> dict[str, Any]:
        return {"value": "ok"}

    out = call(guarded(spec(optional=False), body, fallback), mk_state(-1.0), mk_deps())
    assert out["value"] == "ok"


@pytest.mark.parametrize(
    ("last_mile_ms", "transit_ms", "expected_s"),
    [(100, 300, 0.2), (0, 0, 0.5), (480, 10, MIN_STEP_S), (900, 900, MIN_STEP_S)],
)
def test_finish_scoring_gets_what_the_slower_branch_left(
    last_mile_ms: int, transit_ms: int, expected_s: float
) -> None:
    state = mk_state(timings={"last_mile": last_mile_ms, "transit_scoring": transit_ms})
    assert finish_scoring_timeout(state, Budgets()) == pytest.approx(expected_s)


def test_budgets_come_from_the_settings_in_seconds() -> None:
    budgets = Budgets.from_settings(Settings(budget_route_planner_ms=900, deadline_ms=1500))
    assert budgets.route_planner_s == 0.9 and budgets.deadline_s == 1.5
    assert budgets.route_planner_retry_s == 1.0  # the default, BUDGET_ROUTE_PLANNER_RETRY_MS
    assert Budgets.from_settings(Settings()).last_mile_scoring_s == 0.5


# --------------------------------------------------------------------------- form -> ParsedRequest


def form(**overrides: Any) -> PlanRequest:
    body: dict[str, Any] = {
        "request_id": "r_form",
        "input_type": "form",
        "now": ts("08:15"),
        "form": {"origin": HINJEWADI.model_dump(), "destination": SWARGATE.model_dump()},
    }
    for key, value in overrides.items():
        if key in ("depart_after", "constraints"):
            body["form"][key] = value
        else:
            body[key] = value
    return PlanRequest.model_validate(body)


SLIDERS = Weights(time=0.5, cost=0.1, safety=0.1, crowd=0.1, walk=0.1, on_time=0.1)
SAVED = Weights(time=0.1, cost=0.5, safety=0.1, crowd=0.1, walk=0.1, on_time=0.1)


def test_form_defaults_now_english_day_weights_and_nothing_invented() -> None:
    parsed = parsed_from_form(form(), Settings())
    assert parsed.depart_after == dt("08:15")
    assert parsed.language == "en" and parsed.confidence == 1.0
    assert parsed.weights == DEFAULT_WEIGHTS
    c = parsed.constraints
    assert c.max_cost_inr is None and c.arrive_by is None and c.max_walk_m is None
    assert c.min_p_on_time is None  # no deadline -> no on-time threshold


def test_form_min_p_on_time_from_config_only_with_a_deadline() -> None:
    parsed = parsed_from_form(form(constraints={"arrive_by": ts("09:00")}), Settings())
    assert parsed.constraints.min_p_on_time == 0.7
    own = {"arrive_by": ts("09:00"), "min_p_on_time": 0.9}
    assert parsed_from_form(form(constraints=own), Settings()).constraints.min_p_on_time == 0.9


def test_form_saved_max_walk_fills_only_a_missing_limit() -> None:
    defaults = UserDefaults(max_walk_m=400)
    assert parsed_from_form(form(), Settings(), defaults).constraints.max_walk_m == 400
    stated = form(constraints={"max_walk_m": 1000})
    assert parsed_from_form(stated, Settings(), defaults).constraints.max_walk_m == 1000


def test_form_weights_sliders_then_saved_then_profile() -> None:
    saved = UserDefaults(weights=SAVED)
    sliders = {"weights": SLIDERS.model_dump(), "night_mode": False}
    assert parsed_from_form(form(ui_overrides=sliders), Settings(), saved).weights == SLIDERS
    assert parsed_from_form(form(), Settings(), saved).weights == SAVED
    night = form(ui_overrides={"night_mode": True})
    assert parsed_from_form(night, Settings()).weights == NIGHT_WEIGHTS
    after_sunset = form(depart_after=ts("21:30"))
    assert parsed_from_form(after_sunset, Settings()).weights == NIGHT_WEIGHTS


def test_form_saved_night_mode_applies_unless_the_request_switches_it_on() -> None:
    on, off = UserDefaults(night_mode="on"), UserDefaults(night_mode="off")
    assert parsed_from_form(form(), Settings(), on).weights == NIGHT_WEIGHTS  # 08:15, daylight
    after_sunset = form(depart_after=ts("21:30"))
    assert parsed_from_form(after_sunset, Settings(), off).weights == DEFAULT_WEIGHTS
    assert parsed_from_form(after_sunset, Settings(), UserDefaults()).weights == NIGHT_WEIGHTS
    # the app sends night_mode false when its toggle is off: not an override, the saved one counts
    toggle_off = form(ui_overrides={"weights": None, "night_mode": False})
    assert parsed_from_form(toggle_off, Settings(), on).weights == NIGHT_WEIGHTS
    toggle_on = form(depart_after=ts("12:00"), ui_overrides={"night_mode": True})
    assert parsed_from_form(toggle_on, Settings(), off).weights == NIGHT_WEIGHTS
    # saved weights still beat any profile
    mine = UserDefaults(weights=SAVED, night_mode="on")
    assert parsed_from_form(form(), Settings(), mine).weights == SAVED


def test_form_language_hint_and_depart_after_are_used() -> None:
    parsed = parsed_from_form(form(language_hint="mr", depart_after=ts("10:00")), Settings())
    assert parsed.language == "mr" and parsed.depart_after == dt("10:00")


# --------------------------------------------------------------------------- display (O3)


def test_polyline_matches_the_reference_encoding() -> None:
    # the worked example of Google's encoded polyline algorithm
    points = [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)]
    assert encode_polyline(points) == "_p~iF~ps|U_ulLnnqC_mqNvxq`@"


def journey_with_bare_stops() -> Journey:
    """bus_journey's stops carry only stop_id (no name, lat, lon, short name)."""
    return bus_journey("08:10", "09:00", board="PUN:HINJ_PH1", alight="PUN:SWARGATE")


DATA = DisplayData(
    stops={
        "PUN:HINJ_PH1": StopInfo("Hinjewadi Phase 1", 18.5918, 73.7383, name_hi="हिंजवडी फेज़ 1",
                                 name_mr="हिंजवडी फेज 1"),
        "PUN:SWARGATE": StopInfo("Swargate", 18.5018, 73.8636),
    },
    routes={"PUN:125": "125"},
)  # fmt: skip


def test_ids_in_lists_every_stop_and_route() -> None:
    assert ids_in([journey_with_bare_stops()]) == ({"PUN:HINJ_PH1", "PUN:SWARGATE"}, {"PUN:125"})


def test_enrich_fills_names_coordinates_short_name_and_polyline() -> None:
    out = enrich(journey_with_bare_stops(), DATA, "en")
    walk, bus = out.legs
    assert walk.to.stop_name == "Hinjewadi Phase 1"
    assert (walk.to.lat, walk.to.lon) == (18.5918, 73.7383)
    assert bus.to.stop_name == "Swargate" and bus.route_short_name == "125"
    assert journey_points(out) == [(18.5913, 73.7389), (18.5918, 73.7383), (18.5018, 73.8636)]
    assert out.polyline == encode_polyline(journey_points(out))


def test_enrich_uses_the_users_language_and_falls_back_to_english() -> None:
    hi = enrich(journey_with_bare_stops(), DATA, "hi").legs[1]
    assert hi.from_.stop_name == "हिंजवडी फेज़ 1"
    assert hi.to.stop_name == "Swargate"  # no Hindi name in the table


def test_enrich_keeps_what_the_planner_gave() -> None:
    journey = journey_with_bare_stops()
    bus = journey.legs[1].model_copy(update={"route_short_name": "125 Ltd"})
    given = journey.model_copy(update={"legs": [journey.legs[0], bus], "polyline": "abc"})
    out = enrich(given, DATA, "en")
    assert out.legs[1].route_short_name == "125 Ltd" and out.polyline == "abc"


def test_enrich_without_data_still_draws_from_known_coordinates() -> None:
    out = enrich(journey_with_bare_stops(), DisplayData(), "en")
    assert out.legs[1].from_.stop_name is None
    assert out.polyline is None  # only the origin has coordinates: nothing to draw
