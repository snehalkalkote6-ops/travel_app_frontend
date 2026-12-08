"""Every aggregation rule of Backend Guide 10.3, each on a tiny hand-made journey.

Walking is 80 m/min, so 800 m = 10 min. Times are Monday 2026-11-16 in +05:30.
"""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Any

import pytest

from app.agents.scoring import aggregate as agg
from app.agents.scoring.aggregate import CrowdOutcome, LegOutcome, SafetyOutcome
from app.schemas.common import DEFAULT_WEIGHTS, IST, NIGHT_WEIGHTS, Weights
from app.schemas.journey import Journey
from app.utils.sunset import sunrise, sunset
from tests.otp_fakes import dt, ts

SPEED = 80.0
SLACK = 15.0
ORIGIN = {"name": "Origin", "lat": 18.5913, "lon": 73.7389}
DEST = {"name": "Destination", "lat": 18.5100, "lon": 73.8700}


def stop(stop_id: str) -> dict[str, Any]:
    return {"stop_id": stop_id, "lat": 18.55, "lon": 73.80}


def leg(lid: str, mode: str, dep: str, arr: str, dist: int = 0, frm: Any = None, to: Any = None,
        route: str | None = None) -> dict[str, Any]:  # fmt: skip
    data: dict[str, Any] = {
        "leg_id": lid,
        "mode": mode,
        "from": frm or ORIGIN,
        "to": to or DEST,
        "depart": ts(dep),
        "arrive": ts(arr),
        "distance_m": dist,
    }
    if route:
        data.update(route_id=route, trip_id=f"{route}_T")
    return data


def journey(*legs: dict[str, Any], **extra: Any) -> Journey:
    first, last = dt(legs[0]["depart"]), dt(legs[-1]["arrive"])
    return Journey.model_validate(
        {
            "journey_id": "j_1",
            "city": "pune",
            "legs": list(legs),
            "transfers": 0,
            "scheduled_total_min": (last - first).total_seconds() / 60,
            **extra,
        }
    )


def mile(mode: str, dist: int, *, cost: float = 0, wait: float = 0, est: bool = False,
         access: dict[str, Any] | None = None) -> dict[str, Any]:  # fmt: skip
    m: dict[str, Any] = {"mode": mode, "distance_m": dist, "duration_min": 5, "cost_inr": cost,
                         "wait_p50_min": wait, "is_estimate": est}  # fmt: skip
    if access is not None:
        m["accessibility"] = access
    return m


# walk 800 m 08:00-08:10, wait 2 min, bus 08:12-08:42, walk 160 m 08:42-08:44
WALK_BUS_WALK = journey(
    leg("l1", "walk", "08:00", "08:10", 800, ORIGIN, stop("PUN:A")),
    leg("l2", "bus", "08:12", "08:42", 15000, stop("PUN:A"), stop("PUN:B"), "PUN:125"),
    leg("l3", "walk", "08:42", "08:44", 160, stop("PUN:B"), DEST),
)
BUS_DELAY = {"l2": LegOutcome(delay_p50=3, delay_p90=8, p_on_time=0.8)}

# same bus, but an auto replaces the last walk: it waits 6 min (the gap) then drives
WALK_BUS_AUTO = journey(
    leg("l1", "walk", "08:05", "08:10", 400, ORIGIN, stop("PUN:A")),
    leg("l2", "bus", "08:10", "08:40", 15000, stop("PUN:A"), stop("PUN:B"), "PUN:125"),
    leg("l3", "auto", "08:46", "08:52", 1100, stop("PUN:B"), DEST),
    first_mile=mile("walk", 400),
    last_mile=mile("auto", 1100, cost=35, wait=6, est=True),
)
CAB = journey(leg("l1", "cab", "08:15", "08:38", 18000))


# --------------------------------------------------------------------------- time


def test_time_p50_adds_walks_waits_and_bus_with_typical_delay() -> None:
    # 10 (800 m) + 2 wait at the stop + 30 bus + 3 delay + 2 (160 m) = 47
    assert agg.time_min(WALK_BUS_WALK, BUS_DELAY, SPEED) == 47.0


def test_time_p90_uses_the_bad_day_delay() -> None:
    # 10 + 2 + 30 + 8 + 2 = 52
    assert agg.time_min(WALK_BUS_WALK, BUS_DELAY, SPEED, quantile="p90") == 52.0


def test_auto_mile_counts_its_wait_once_and_the_eta_instead_of_the_timetable() -> None:
    outcomes = {"l3": LegOutcome(eta_p50=7, eta_p90=10)}
    # 5 (400 m) + 30 bus + 7 eta + 6 auto wait; the 6 min gap before the auto is the same wait
    assert agg.time_min(WALK_BUS_AUTO, outcomes, SPEED) == 48.0
    assert agg.time_min(WALK_BUS_AUTO, outcomes, SPEED, quantile="p90") == 51.0  # wait stays p50


def test_road_leg_without_eta_falls_back_to_its_timetable_minutes() -> None:
    assert agg.time_min(CAB, {}, SPEED) == 23.0


# --------------------------------------------------------------------------- slack and on time


def test_slack_is_arrive_by_minus_scheduled_arrival_or_the_default() -> None:
    assert agg.slack_min(WALK_BUS_WALK, dt("09:00"), SLACK) == 16.0  # arrives 08:44
    assert agg.slack_min(WALK_BUS_WALK, dt("08:40"), SLACK) == -4.0  # already late
    assert agg.slack_min(WALK_BUS_WALK, None, SLACK) == 15.0


def test_p_on_time_is_the_worst_transit_leg() -> None:
    two_buses = journey(
        leg("l1", "bus", "08:00", "08:20", 5000, stop("PUN:A"), stop("PUN:B"), "PUN:1"),
        leg("l2", "bus", "08:25", "08:50", 6000, stop("PUN:B"), stop("PUN:C"), "PUN:2"),
    )
    outcomes = {"l1": LegOutcome(p_on_time=0.9), "l2": LegOutcome(p_on_time=0.7)}
    assert agg.p_on_time(two_buses, outcomes, 50, 60, None, SLACK) == 0.7
    sure = {"l1": LegOutcome(p_on_time=0.999), "l2": LegOutcome(p_on_time=0.995)}
    assert agg.p_on_time(two_buses, sure, 50, 60, None, SLACK) == 0.98  # clipped


@pytest.mark.parametrize(
    ("available", "expected"),
    [(30, 0.5), (40, 0.9), (35, 0.7), (20, 0.1), (5, 0.02), (60, 0.98)],
)
def test_road_curve_goes_through_p50_and_p90(available: float, expected: float) -> None:
    assert agg.p_on_time_road(available, 30, 40) == expected


def test_road_curve_without_spread_is_a_step() -> None:
    assert agg.p_on_time_road(30, 30, 30) == 0.98
    assert agg.p_on_time_road(29, 30, 30) == 0.02


def test_road_only_journey_uses_the_curve_with_the_time_available() -> None:
    # arrive_by 08:50, leaves 08:15: 35 min available between p50 30 and p90 40 -> 0.7
    assert agg.p_on_time(CAB, {}, 30, 40, dt("08:50"), SLACK) == 0.7
    # no deadline: available = p50 + 15 -> beyond p90 -> 0.98
    assert agg.p_on_time(CAB, {}, 30, 40, None, SLACK) == 0.98


def test_transit_leg_without_an_answer_falls_back_to_the_curve() -> None:
    # no delay answer for the bus: leaves 08:00, deadline 08:35 = 35 min, p50 30, p90 40 -> 0.7
    assert agg.p_on_time(WALK_BUS_WALK, {}, 30, 40, dt("08:35"), SLACK) == 0.7


# --------------------------------------------------------------------------- money


def test_total_cost_adds_bus_fare_and_the_priced_auto_mile() -> None:
    outcomes = {"l2": LegOutcome(fare_inr=20, fare_is_estimate=False)}
    # 20 + 35, the auto mile is an estimate
    assert agg.total_cost(WALK_BUS_AUTO, outcomes) == agg.Cost(55.0, True, True)
    assert agg.total_cost(WALK_BUS_WALK, outcomes) == agg.Cost(20.0, False, True)  # exact


def test_a_paid_leg_without_any_price_makes_the_cost_unknown_never_rs_0() -> None:
    """R1: the bus fare is missing (model and stub failed): known part 0, flagged unknown."""
    assert agg.total_cost(WALK_BUS_WALK, {}) == agg.Cost(0.0, True, False)
    # the auto mile is priced, the bus is not: the known part is the Rs 35 mile
    assert agg.total_cost(WALK_BUS_AUTO, {}) == agg.Cost(35.0, True, False)
    assert agg.total_cost(CAB, {"l1": LegOutcome(fare_inr=310, fare_is_estimate=True)}) == (
        agg.Cost(310.0, True, True)
    )


# --------------------------------------------------------------------------- crowd


def crowd_of(load: float) -> CrowdOutcome:
    return CrowdOutcome(load, agg.level_for(load), agg.seat_for(load))


def test_crowd_comes_from_the_worst_transit_leg() -> None:
    two_buses = journey(
        leg("l1", "bus", "08:00", "08:20", 5000, stop("PUN:A"), stop("PUN:B"), "PUN:1"),
        leg("l2", "bus", "08:25", "08:50", 6000, stop("PUN:B"), stop("PUN:C"), "PUN:2"),
    )
    outcomes = {"l1": LegOutcome(crowd=crowd_of(55)), "l2": LegOutcome(crowd=crowd_of(82))}
    assert agg.crowd(two_buses, outcomes) == ("High", 0.82, 0.04)


def test_crowd_without_transit_is_empty_and_unknown_transit_is_neutral() -> None:
    assert agg.crowd(CAB, {}) == ("Low", 0.0, 1.0)
    assert agg.crowd(WALK_BUS_WALK, {}) == ("Medium", 0.5, 0.5)


@pytest.mark.parametrize(
    ("mode", "hm", "level", "score"),
    [("metro", "08:30", "High", 0.75), ("metro", "13:00", "Low", 0.35),
     ("metro", "23:00", "Low", 0.15), ("train", "18:00", "High", 0.95),
     ("train", "13:00", "Medium", 0.45), ("train", "07:30", "High", 0.70)],
)  # fmt: skip
def test_metro_and_train_use_the_rule_table(mode: str, hm: str, level: str, score: float) -> None:
    result = agg.rail_crowd(mode, dt(hm))
    assert (result.crowd_level, result.crowd_score, result.is_estimate) == (level, score, True)


def test_crowd_levels_and_seat_chance_follow_the_load() -> None:
    assert [agg.level_for(x) for x in (39, 40, 69, 70)] == ["Low", "Medium", "Medium", "High"]
    assert (agg.seat_for(0), agg.seat_for(85), agg.seat_for(42.5)) == (0.98, 0.02, 0.5)


# --------------------------------------------------------------------------- safety


def test_safety_is_the_weakest_point_with_its_factors() -> None:
    points = [
        SafetyOutcome(0.75, {"lighting": 0.8}),
        SafetyOutcome(0.58, {"lighting": 0.49, "activity": 0.33}),
        SafetyOutcome(0.66, {"lighting": 0.7}),
    ]
    assert agg.safety(points) == (0.58, {"lighting": 0.49, "activity": 0.33})


def test_safety_without_any_answer_is_neutral() -> None:
    assert agg.safety([]) == (0.5, None)


# --------------------------------------------------------------------------- walking


def test_walk_m_adds_every_walking_leg() -> None:
    assert agg.walk_m(WALK_BUS_WALK) == 960
    assert agg.walk_m(WALK_BUS_AUTO) == 400
    assert agg.walk_m(CAB) == 0


GOOD = {"step_free": True, "footpath_quality": "good"}
STEPS = {"step_free": False, "footpath_quality": "poor"}


def test_step_free_only_if_every_walk_is_and_footpath_is_the_worst() -> None:
    legs = WALK_BUS_WALK.model_dump(mode="json", by_alias=True)["legs"]
    j = journey(*legs, first_mile=mile("walk", 800, access=GOOD),
                last_mile=mile("walk", 160, access=STEPS))  # fmt: skip
    result = agg.accessibility(j)
    assert (result.step_free, result.footpath_quality, result.is_known) == (False, "poor", True)

    both_good = journey(*WALK_BUS_WALK.model_dump(mode="json", by_alias=True)["legs"],
                        first_mile=mile("walk", 800, access=GOOD),
                        last_mile=mile("walk", 160, access=GOOD))  # fmt: skip
    assert agg.accessibility(both_good).step_free is True


def test_a_walk_without_tags_is_unknown_and_not_step_free() -> None:
    result = agg.accessibility(WALK_BUS_WALK)  # no first_mile / last_mile blocks
    assert (result.step_free, result.footpath_quality, result.is_known) == (False, "fair", False)


def test_no_walking_is_step_free() -> None:
    assert agg.accessibility(CAB).model_dump() == {"step_free": True, "footpath_quality": "good",
                                                  "is_known": True}  # fmt: skip


# --------------------------------------------------------------------------- night mode


def test_sunset_and_sunrise_in_pune() -> None:
    def near(t: time, hh: int, mm: int) -> bool:
        return abs((t.hour * 60 + t.minute) - (hh * 60 + mm)) <= 5

    assert near(sunset("pune", date(2026, 11, 14)), 17, 57)
    assert near(sunrise("pune", date(2026, 11, 14)), 6, 40)
    assert near(sunset("pune", date(2026, 6, 21)), 19, 13)


@pytest.mark.parametrize(
    ("when", "override", "night"),
    [("2026-11-14T18:30:00+05:30", False, True), ("2026-11-14T17:00:00+05:30", False, False),
     ("2026-11-15T05:30:00+05:30", False, True), ("2026-11-14T12:00:00+05:30", True, True),
     ("2026-06-21T18:30:00+05:30", False, False)],  # June: the sun sets after 19:00
)  # fmt: skip
def test_night_mode_after_sunset_or_when_switched_on(
    when: str, override: bool, night: bool
) -> None:
    assert agg.night_mode("pune", datetime.fromisoformat(when).astimezone(IST), override) is night


@pytest.mark.parametrize(
    ("hm", "override", "saved", "night"),
    [("12:00", False, "on", True), ("21:30", False, "off", False), ("21:30", False, "auto", True),
     ("12:00", False, "auto", False), ("12:00", True, "off", True)],  # the request's true wins
)  # fmt: skip
def test_saved_night_mode_on_off_auto(hm: str, override: bool, saved: str, night: bool) -> None:
    when = datetime.fromisoformat(f"2026-11-14T{hm}:00+05:30")
    assert agg.night_mode("pune", when, override, saved) is night  # type: ignore[arg-type]


def test_night_profile_only_without_user_weights() -> None:
    mine = Weights(time=0.5, cost=0.1, safety=0.1, crowd=0.1, walk=0.1, on_time=0.1)
    assert agg.weights_for(None, night=True) == NIGHT_WEIGHTS
    assert agg.weights_for(None, night=False) == DEFAULT_WEIGHTS
    assert agg.weights_for(mine, night=True) == mine
