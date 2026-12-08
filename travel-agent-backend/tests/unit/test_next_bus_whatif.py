"""Agent 6, Next-bus and What-If: the rule (every branch), peak windows, what-if offsets, latest
safe departure, later departures as journeys, and the agent on stub models (no ML server, no DB).
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest

from app.agents import scoring
from app.agents.decision.candidate import Candidate
from app.agents.next_bus_whatif import next_bus_rule as rule
from app.agents.next_bus_whatif import peak_hours
from app.agents.next_bus_whatif import run as run_agent
from app.agents.next_bus_whatif.departures import (
    Trip,
    board_trip,
    trip_gaps,
    trips,
)
from app.agents.next_bus_whatif.whatif import (
    MAX_STEPS,
    best_option,
    latest_safe,
    resolve_offsets,
    safe_grid,
    shift,
)
from app.agents.scoring import TransitAnswers
from app.agents.scoring.inputs import ScoringContext
from app.clients.model_client import ModelClient
from app.core.config import MODEL_NAMES, Settings
from app.data.headways import Gaps
from app.schemas.common import DEFAULT_WEIGHTS, Accessibility, Constraints, Weights
from app.schemas.journey import Journey
from app.schemas.request import ParsedRequest
from app.schemas.scoring import Metrics, ScoredJourney
from app.stubs import _base
from tests.otp_fakes import dt, parsed_request, ts

# --------------------------------------------------------------------------- helpers

ORIGIN = {"name": "Origin", "lat": 18.5913, "lon": 73.7389}
DEST = {"name": "Destination", "lat": 18.5100, "lon": 73.8700}


def stop(stop_id: str, lat: float = 18.55) -> dict[str, Any]:
    return {"stop_id": stop_id, "lat": lat, "lon": 73.80}


def leg(
    lid: str,
    mode: str,
    dep: str,
    arr: str,
    dist: int,
    frm: Any,
    to: Any,
    route: str | None = None,
    trip: str | None = None,
    **extra: Any,
) -> dict[str, Any]:
    data = {"leg_id": lid, "mode": mode, "from": frm, "to": to, "depart": ts(dep),
            "arrive": ts(arr), "distance_m": dist, **extra}  # fmt: skip
    if route:
        data.update(route_id=route, trip_id=trip or f"{route}_{dep.replace(':', '')}")
    return data


def journey(jid: str, *legs: dict[str, Any], **extra: Any) -> Journey:
    total = (dt(legs[-1]["arrive"]) - dt(legs[0]["depart"])).total_seconds() / 60
    data = {"journey_id": jid, "city": "pune", "legs": list(legs), "transfers": 0}
    return Journey.model_validate({**data, "scheduled_total_min": total, **extra})


def nd(trip: str, depart: str, arrive: str) -> dict[str, str]:
    return {"trip_id": trip, "depart": ts(depart), "arrive": ts(arrive)}


def bus_125(
    nexts: tuple[tuple[str, str], ...] = (("08:18", "08:50"), ("08:30", "09:02")),
) -> Journey:
    """Walk 08:00-08:10, Bus 125 08:12-08:42 (stop 3 of 12), walk to 08:44; later buses."""
    return journey(
        "j_bus",
        leg("l1", "walk", "08:00", "08:10", 800, ORIGIN, stop("PUN:A")),
        leg("l2", "bus", "08:12", "08:42", 15000, stop("PUN:A"), stop("PUN:B", 18.52), "PUN:125",
            trip="PUN:125_0812", stop_sequence=3, stops_total=12),
        leg("l3", "walk", "08:42", "08:44", 160, stop("PUN:B", 18.52), DEST),
        next_departures=[nd(f"PUN:125_{d.replace(':', '')}", d, a) for d, a in nexts],
    )  # fmt: skip


CAB = journey("j_cab", leg("l1", "cab", "08:05", "08:30", 18000, ORIGIN, DEST))

# Headways table answer for the 08:12 bus: 20 min since the previous bus (a full stop), so the
# crowd stub says High at peak; the 08:18 bus comes 6 min later and is Medium.
FULL_STOP = ScoringContext(gaps={("PUN:125", "PUN:A", dt("08:12")): Gaps(20.0, 6.0)})


def stub_models() -> ModelClient:
    return ModelClient(
        settings=Settings(_env_file=None),
        use_stub=dict.fromkeys(MODEL_NAMES, True),
        transport=httpx.MockTransport(lambda r: httpx.Response(503)),
    )


def request(
    depart_after: str = "08:00", arrive_by: str | None = "09:30", **change: Any
) -> ParsedRequest:
    parsed = parsed_request(depart_after, arrive_by=arrive_by)
    constraints = parsed.constraints.model_dump()
    if arrive_by is not None:
        constraints["min_p_on_time"] = 0.7
    constraints.update(change.pop("constraints", {}))
    return parsed.model_copy(update={"constraints": Constraints(**constraints), **change})


async def scored_for(journeys: list[Journey], parsed: ParsedRequest, ctx: ScoringContext,
                     models: ModelClient) -> list[ScoredJourney]:  # fmt: skip
    return await scoring.run(
        journeys, parsed, models=models, transit=TransitAnswers({}, [], ctx), warnings=[]
    )


# --------------------------------------------------------------------------- the rule

T0 = dt("08:00")


def bus(minutes: float, crowd: str, *, p: float = 0.9, arrive_min: float = 45.0,
        cost: float = 35.0, trip: str | None = None) -> rule.BusOption:  # fmt: skip
    return rule.BusOption(
        trip_id=trip or f"PUN:125_{int(minutes):02d}",
        depart=T0 + timedelta(minutes=minutes),
        crowd_level=crowd,
        seat_chance={"High": 0.05, "Medium": 0.6, "Low": 0.9}[crowd],
        p_on_time=p,
        arrival_p50=T0 + timedelta(minutes=arrive_min),
        cost_inr=cost,
    )


DEADLINE = T0 + timedelta(minutes=60)

# Document 2's example: bus1 in 3 min is High, bus2 in 9 min is Medium, 0.9 on time if waiting.
BUS1 = bus(3, "High", p=0.95, arrive_min=40)
BUS2 = bus(9, "Medium", p=0.9, arrive_min=46)
PARAMS = rule.RuleParams(
    crowd_weight=0.15,
    crowd_weight_threshold=0.15,
    max_extra_wait_min=10,
    min_p_on_time=0.7,
    arrive_by=DEADLINE,
    max_cost_inr=100,
)


def test_all_conditions_hold_wait_for_the_next_bus() -> None:
    out = rule.decide([BUS1, BUS2], PARAMS)
    assert out == rule.RuleOutcome("wait", rule.WAIT, chosen=1, considered=1, extra_wait_min=6.0)


@pytest.mark.parametrize(
    ("buses", "params", "code"),
    [
        # 1. bus1 is not High
        ([replace(BUS1, crowd_level="Medium"), replace(BUS2, crowd_level="Low")], PARAMS,
         rule.BUS_NOT_CROWDED),
        # 2. bus2 is not at least one level lower
        ([BUS1, replace(BUS2, crowd_level="High")], PARAMS, rule.NO_LESS_CROWDED_BUS),
        # 3. extra wait above MAX_EXTRA_WAIT_MIN (3 -> 14 min = 11 min)
        ([BUS1, replace(BUS2, depart=T0 + timedelta(minutes=14))], PARAMS, rule.WAIT_TOO_LONG),
        # 4. p_on_time_if_wait below min_p_on_time
        ([BUS1, replace(BUS2, p_on_time=0.65)], PARAMS, rule.LOW_ON_TIME_IF_WAIT),
        # 5. the user does not weigh crowding enough
        ([BUS1, BUS2], replace(PARAMS, crowd_weight=0.10), rule.CROWD_NOT_PRIORITY),
        # 6a. deadline no longer met after waiting (on-time chance still fine)
        ([BUS1, replace(BUS2, arrival_p50=T0 + timedelta(minutes=61))], PARAMS, rule.LATE_IF_WAIT),
        # 6b. budget no longer met after waiting
        ([BUS1, replace(BUS2, cost_inr=101.0)], PARAMS, rule.OVER_BUDGET_IF_WAIT),
        # no later bus at all
        ([BUS1], PARAMS, rule.NO_LATER_BUS),
    ],
    ids=["bus1_not_high", "bus2_not_lower", "wait_too_long", "low_p_on_time", "crowd_weight_low",
         "late", "over_budget", "no_later_bus"],
)  # fmt: skip
def test_each_condition_failing_alone_means_take_now(
    buses: list[rule.BusOption], params: rule.RuleParams, code: str
) -> None:
    out = rule.decide(buses, params)
    assert out.decision == "take_now"
    assert out.reason_code == code
    assert out.chosen is None and out.extra_wait_min == 0.0


@pytest.mark.parametrize(
    ("buses", "params"),
    [
        ([BUS1, replace(BUS2, depart=T0 + timedelta(minutes=13))], PARAMS),  # wait exactly 10
        ([BUS1, replace(BUS2, p_on_time=0.7)], PARAMS),  # exactly min_p_on_time
        ([BUS1, BUS2], replace(PARAMS, crowd_weight=0.15 - 1e-12)),  # normalised 0.15
        ([BUS1, replace(BUS2, arrival_p50=DEADLINE)], PARAMS),  # arrives exactly on time
        ([BUS1, replace(BUS2, cost_inr=100.0)], PARAMS),  # exactly the budget
        ([BUS1, replace(BUS2, crowd_level="Low")], PARAMS),  # two levels lower
    ],
    ids=["wait_10", "p_equal", "weight_noise", "arrive_equal", "cost_equal", "high_to_low"],
)
def test_boundaries_are_inclusive(buses: list[rule.BusOption], params: rule.RuleParams) -> None:
    assert rule.decide(buses, params).decision == "wait"


def test_without_deadline_or_budget_those_checks_are_skipped() -> None:
    params = replace(PARAMS, min_p_on_time=None, arrive_by=None, max_cost_inr=None)
    late_and_dear = replace(BUS2, p_on_time=0.3, arrival_p50=T0 + timedelta(hours=3), cost_inr=999)
    assert rule.decide([BUS1, late_and_dear], params).decision == "wait"


def test_the_first_later_bus_that_passes_is_chosen() -> None:
    bus2 = bus(6, "High")
    bus3 = bus(9, "Medium", trip="PUN:125_09b")
    bus4 = bus(12, "Low")
    out = rule.decide([BUS1, bus2, bus3, bus4], PARAMS)
    assert (out.decision, out.chosen, out.extra_wait_min) == ("wait", 2, 6.0)


def test_take_now_reason_is_about_the_first_less_crowded_bus() -> None:
    bus2 = bus(6, "High")
    bus3 = bus(15, "Medium")  # 12 min after bus1
    bus4 = bus(16, "Low", p=0.5)
    out = rule.decide([BUS1, bus2, bus3, bus4], PARAMS)
    assert (out.decision, out.reason_code, out.considered) == ("take_now", rule.WAIT_TOO_LONG, 2)


def test_every_later_bus_high_says_no_less_crowded_bus() -> None:
    out = rule.decide([BUS1, bus(6, "High"), bus(9, "High")], PARAMS)
    assert (out.reason_code, out.considered) == (rule.NO_LESS_CROWDED_BUS, 1)


def test_decide_needs_a_bus() -> None:
    with pytest.raises(ValueError):
        rule.decide([], PARAMS)


def test_settings_defaults_match_the_guide() -> None:
    cfg = Settings(_env_file=None)
    assert cfg.crowd_weight_threshold == 0.15 and cfg.max_extra_wait_min == 10


# --------------------------------------------------------------------------- peak hours


def test_every_city_has_ordered_windows() -> None:
    for city in ("pune", "mumbai", "nashik"):
        spans = peak_hours.windows(city)
        assert len(spans) == 2
        assert spans[0].end <= spans[1].start


def test_pune_windows_match_the_stub_peak_hours() -> None:
    for hour in range(24):
        for minute in (0, 59):
            when = dt(f"{hour:02d}:{minute:02d}")
            assert peak_hours.is_peak("pune", when) == _base.is_peak(hour), when


def test_peaks_differ_by_city() -> None:
    at = dt("07:45")
    assert peak_hours.is_peak("mumbai", at)
    assert not peak_hours.is_peak("pune", at) and not peak_hours.is_peak("nashik", at)
    assert peak_hours.is_peak("pune", dt("20:30")) and not peak_hours.is_peak("nashik", dt("20:30"))


@pytest.mark.parametrize(
    ("now", "peak", "after"),
    [
        ("07:40", "09:00", "11:00"),  # before the morning peak: its busiest moment
        ("08:30", "09:00", "11:00"),  # inside, before the busiest moment
        ("09:30", "09:30", "11:00"),  # inside, past it: now is the peak
        ("13:00", "18:30", "21:00"),  # between peaks: the evening one
        ("22:00", None, None),  # no peak left today
    ],
)
def test_peak_and_after_peak_departures(now: str, peak: str | None, after: str | None) -> None:
    assert peak_hours.peak_departure("pune", dt(now)) == (dt(peak) if peak else None)
    assert peak_hours.after_peak_departure("pune", dt(now)) == (dt(after) if after else None)


def test_a_window_must_be_ordered() -> None:
    from datetime import time

    with pytest.raises(ValueError):
        peak_hours.PeakWindow(time(9, 0), time(8, 0), time(10, 0))


# --------------------------------------------------------------------------- what-if offsets


def test_offsets_0_20_peak_after_peak() -> None:
    times = resolve_offsets(dt("07:40"), "pune")
    assert [(t.label, t.depart, t.shift_min) for t in times] == [
        ("Leave now", dt("07:40"), 0.0),
        ("Leave +20 min", dt("08:00"), 20.0),
        ("Peak", dt("09:00"), 80.0),
        ("After peak", dt("11:00"), 200.0),
    ]


def test_offsets_use_the_city_windows() -> None:
    nashik = resolve_offsets(dt("07:40"), "nashik")
    assert [t.depart for t in nashik][2:] == [dt("09:30"), dt("10:30")]


def test_peak_already_now_is_not_listed_twice() -> None:
    times = resolve_offsets(dt("09:30"), "pune")
    assert [t.label for t in times] == ["Leave now", "Leave +20 min", "After peak"]


def test_no_peak_left_today_keeps_only_the_minute_offsets() -> None:
    times = resolve_offsets(dt("22:00"), "pune")
    assert [t.label for t in times] == ["Leave now", "Leave +20 min"]


def test_custom_and_invalid_offsets() -> None:
    assert [t.label for t in resolve_offsets(dt("12:00"), "pune", [45])] == ["Leave +45 min"]
    with pytest.raises(ValueError):
        resolve_offsets(dt("12:00"), "pune", ["rush"])
    with pytest.raises(ValueError):
        resolve_offsets(dt("12:00"), "pune", [-5])


def test_shift_moves_every_leg_and_drops_later_departures() -> None:
    moved = shift(bus_125(), 20, "j_bus+20")
    original = bus_125()
    assert moved.journey_id == "j_bus+20" and moved.next_departures == []
    for a, b in zip(original.legs, moved.legs, strict=True):
        assert b.depart - a.depart == timedelta(minutes=20) == b.arrive - a.arrive
        assert b.trip_id == a.trip_id


def metrics(time_min: float, cost: float, p: float, crowd: float = 0.5) -> Metrics:
    return Metrics(
        time_min_p50=time_min, time_min_p90=time_min + 10, p_on_time=p, total_cost_inr=cost,
        cost_is_estimate=False, crowd_level="Medium", crowd_score=crowd, seat_chance=0.5,
        safety_score=0.7, walk_m=300, accessibility=Accessibility(step_free=True,
        footpath_quality="good"),
    )  # fmt: skip


def candidate(j: Journey, m: Metrics) -> Candidate:
    return Candidate(j, ScoredJourney(journey_id=j.journey_id, metrics=m))


def test_best_option_prefers_a_journey_that_meets_the_limits() -> None:
    parsed = request("08:00", "09:00", constraints={"max_cost_inr": 100})
    fast_but_dear = candidate(CAB, metrics(25, 250, 0.95))  # over budget
    slow_but_ok = candidate(bus_125(), metrics(50, 35, 0.8))
    assert best_option([fast_but_dear, slow_but_ok], parsed) is slow_but_ok


def test_best_option_when_nothing_passes_is_the_closest() -> None:
    parsed = request("08:00", "08:20", constraints={"max_cost_inr": 100})
    very_late = candidate(bus_125(), metrics(50, 35, 0.1))
    a_bit_late_and_dear = candidate(CAB, metrics(25, 110, 0.5))
    assert best_option([very_late, a_bit_late_and_dear], parsed) is a_bit_late_and_dear
    assert best_option([], parsed) is None


# --------------------------------------------------------------------------- latest safe


def test_latest_safe_steps_back_to_the_first_time_that_meets_the_threshold() -> None:
    points = [(dt("08:20"), 0.5), (dt("08:15"), 0.68), (dt("08:10"), 0.71), (dt("08:05"), 0.9)]
    assert latest_safe(points, 0.7) == dt("08:10")
    assert latest_safe(list(reversed(points)), 0.7) == dt("08:10")  # order of input irrelevant
    assert latest_safe(points, 0.68) == dt("08:15")  # meeting it exactly counts
    assert latest_safe(points, 0.95) is None


def test_safe_grid_starts_at_the_latest_useful_departure_and_ends_now() -> None:
    j = bus_125()  # 44 minutes door to door
    grid = safe_grid(j, dt("07:40"), dt("09:00"))  # latest 08:16 -> 08:15 on the 5-minute clock
    assert grid[0] == dt("08:15") and grid[-1] == dt("07:40")
    assert all(a - b == timedelta(minutes=5) for a, b in zip(grid, grid[1:-1], strict=False))
    assert grid == sorted(grid, reverse=True)


def test_safe_grid_widens_its_step_for_a_far_deadline() -> None:
    grid = safe_grid(bus_125(), dt("06:00"), dt("18:00"))
    assert len(grid) <= MAX_STEPS + 1
    assert grid[-1] == dt("06:00") and (grid[0] - grid[1]) % timedelta(minutes=5) == timedelta(0)


def test_safe_grid_when_already_too_late_is_just_now() -> None:
    assert safe_grid(bus_125(), dt("08:30"), dt("09:00")) == [dt("08:30")]


# --------------------------------------------------------------------------- later departures


def test_trips_are_the_boarding_bus_then_the_next_departures() -> None:
    found = trips(bus_125((("08:18", "08:50"), ("08:30", "09:02"), ("08:40", "09:12"))))
    assert [t.trip_id for t in found] == ["PUN:125_0812", "PUN:125_0818", "PUN:125_0830",
                                          "PUN:125_0840"]  # fmt: skip
    assert found[0] == Trip("PUN:125_0812", dt("08:12"), dt("08:44"))
    assert trips(CAB) == []


def test_board_trip_moves_the_walk_with_the_bus_and_the_rest_with_the_arrival() -> None:
    j = journey(
        "j_bm",
        leg("l1", "walk", "08:00", "08:10", 800, ORIGIN, stop("PUN:A")),
        leg("l2", "bus", "08:12", "08:30", 9000, stop("PUN:A"), stop("PUN:M1"), "PUN:125",
            trip="PUN:125_0812"),
        leg("l3", "metro", "08:35", "08:50", 8000, stop("PUN:M1"), stop("PUN:M2"), "PUN:L1"),
        leg("l4", "walk", "08:50", "08:55", 300, stop("PUN:M2"), DEST),
        next_departures=[nd("PUN:125_0822", "08:22", "09:07")],
    )  # fmt: skip
    later = board_trip(j, Trip("PUN:125_0822", dt("08:22"), dt("09:07")))
    walk, board, metro, last = later.legs
    assert (walk.depart, walk.arrive) == (dt("08:10"), dt("08:20"))  # +10 like the bus
    assert (board.trip_id, board.depart, board.arrive) == ("PUN:125_0822", dt("08:22"), dt("08:42"))
    assert (metro.depart, metro.trip_id) == (dt("08:47"), None)  # +12 like the arrival
    assert later.arrive == dt("09:07") and later.next_departures == []
    assert later.journey_id == "j_bm@0822"


def test_gaps_come_from_the_departure_list_and_the_table_at_the_ends() -> None:
    j = bus_125()
    gaps = trip_gaps(j, trips(j), FULL_STOP.gaps)
    assert gaps == {
        ("PUN:125", "PUN:A", dt("08:12")): Gaps(20.0, 6.0),  # prev from the table
        ("PUN:125", "PUN:A", dt("08:18")): Gaps(6.0, 12.0),
        ("PUN:125", "PUN:A", dt("08:30")): Gaps(12.0, 6.0),  # next: the table's (estimate)
    }
    assert trip_gaps(CAB, [], {}) == {}


# --------------------------------------------------------------------------- the agent


async def test_crowded_bus_now_quieter_one_soon_advises_wait_from_the_schedule() -> None:
    parsed = request("08:00", "09:30")
    models = stub_models()
    scored = await scored_for([bus_125()], parsed, FULL_STOP, models)
    models.calls.clear()

    result = await run_agent(
        scored, [bus_125()], parsed, models=models, transit=TransitAnswers({}, [], FULL_STOP)
    )

    advice = result.next_bus_advice
    assert advice is not None
    assert advice.decision == "wait" and advice.extra_wait_min == 6.0
    assert advice.reason_code == "estimate_from_schedule"  # no live positions
    assert result.rule_code == rule.WAIT
    assert [(b.trip_id, b.arrives_in_min, str(b.crowd_level)) for b in advice.buses] == [
        ("PUN:125_0812", 12.0, "High"),
        ("PUN:125_0818", 18.0, "Medium"),
        ("PUN:125_0830", 30.0, "High"),  # 12 min after the 08:18 one: fuller again
    ]
    assert advice.p_on_time_if_wait is not None and advice.p_on_time_if_wait >= 0.7
    assert "live_bus_missing" in result.warnings
    # ONE batch per model for every bus, what-if time and latest-safe step together (no eta
    # batch at all: nothing here rides an auto or cab)
    sent = [c.model for c in models.calls]
    assert sorted(sent) == sorted(set(sent)) and {"crowd", "delay"} <= set(sent)
    assert next(c for c in models.calls if c.model == "crowd").items  # the buses went in it


async def test_live_positions_keep_the_rule_reason_and_their_arrival_times() -> None:
    parsed = request("08:00", "09:30")
    models = stub_models()
    scored = await scored_for([bus_125()], parsed, FULL_STOP, models)
    live = {"PUN:125_0812": 14.0, "PUN:125_0818": 19.5}
    result = await run_agent(
        scored, [bus_125()], parsed, models=models, transit=TransitAnswers({}, [], FULL_STOP),
        live_arrivals=live,
    )  # fmt: skip
    advice = result.next_bus_advice
    assert advice is not None and advice.reason_code == rule.WAIT
    assert [b.arrives_in_min for b in advice.buses][:2] == [14.0, 19.5]
    assert "live_bus_missing" not in result.warnings


async def test_low_crowd_weight_takes_the_crowded_bus_now() -> None:
    comfort_blind = Weights(time=0.4, cost=0.3, safety=0.1, crowd=0.05, walk=0.1, on_time=0.05)
    parsed = request("08:00", "09:30", weights=comfort_blind)
    models = stub_models()
    scored = await scored_for([bus_125()], parsed, FULL_STOP, models)
    result = await run_agent(
        scored, [bus_125()], parsed, models=models, transit=TransitAnswers({}, [], FULL_STOP)
    )
    assert result.next_bus_advice is not None
    assert result.next_bus_advice.decision == "take_now"
    assert result.next_bus_advice.reason_code == "estimate_from_schedule"
    assert result.rule_code == rule.CROWD_NOT_PRIORITY


async def test_no_transit_in_the_plan_means_no_advice_but_still_what_if() -> None:
    parsed = request("08:00", None)
    models = stub_models()
    scored = await scored_for([CAB], parsed, ScoringContext(), models)
    result = await run_agent(scored, [CAB], parsed, models=models)
    assert result.next_bus_advice is None and "live_bus_missing" not in result.warnings
    assert [w.label for w in result.what_if] == ["Leave now", "Leave +20 min", "Peak", "After peak"]
    assert result.latest_safe_departure is None  # no deadline


async def test_what_if_rows_leave_now_is_the_plan_and_later_rows_are_rescored() -> None:
    parsed = request("07:40", "09:30")
    models = stub_models()
    journeys = [bus_125(), CAB]
    scored = await scored_for(journeys, parsed, FULL_STOP, models)
    result = await run_agent(
        scored, journeys, parsed, models=models, transit=TransitAnswers({}, [], FULL_STOP)
    )
    assert [(w.label, w.depart) for w in result.what_if] == [
        ("Leave now", dt("07:40")), ("Leave +20 min", dt("08:00")), ("Peak", dt("09:00")),
        ("After peak", dt("11:00")),
    ]  # fmt: skip
    plan = next(s for s in scored if s.journey_id == result.top_journey_ids[0])
    now_row = result.what_if[0]
    assert (now_row.time_min, now_row.cost_inr, now_row.p_on_time) == (
        plan.metrics.time_min_p50, plan.metrics.total_cost_inr, plan.metrics.p_on_time
    )  # fmt: skip
    assert result.what_if_journey_ids[0] == plan.journey_id
    # later rows describe moved copies of the top journeys
    tops = set(result.top_journey_ids)
    assert all(jid.split("+")[0] in tops for jid in result.what_if_journey_ids[1:])
    # leaving after the peak with a 09:30 deadline cannot be on time
    assert result.what_if[-1].p_on_time < 0.1


async def test_latest_safe_departure_meets_the_threshold_and_the_next_step_does_not() -> None:
    parsed = request("07:00", "09:00")
    models = stub_models()
    scored = await scored_for([bus_125()], parsed, FULL_STOP, models)
    result = await run_agent(
        scored, [bus_125()], parsed, models=models, transit=TransitAnswers({}, [], FULL_STOP)
    )
    safe = result.latest_safe_departure
    assert safe is not None and dt("07:00") <= safe <= dt("08:16")

    j = bus_125()

    async def p_at(when: datetime) -> float:
        moved = shift(j, (when - j.depart).total_seconds() / 60, f"probe{when:%H%M}")
        [s] = await scored_for([moved], parsed, ScoringContext(), models)
        return s.metrics.p_on_time

    assert await p_at(safe) >= 0.7
    assert await p_at(safe + timedelta(minutes=5)) < 0.7


async def test_nothing_scored_returns_an_empty_result() -> None:
    result = await run_agent([], [], request(), models=stub_models())
    assert result.next_bus_advice is None and result.what_if == []
    assert result.latest_safe_departure is None and result.top_journey_ids == []


def test_default_weights_care_enough_about_crowding() -> None:
    assert DEFAULT_WEIGHTS.crowd >= Settings(_env_file=None).crowd_weight_threshold
