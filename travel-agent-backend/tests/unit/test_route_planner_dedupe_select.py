"""Route planner: duplicate removal, grouping departures into next_departures, and the 30 cap."""

from __future__ import annotations

import pytest

from app.agents.route_planner.dedupe import (
    dedupe,
    group_departures,
    journey_key,
    pattern_key,
)
from app.agents.route_planner.select import best_transit, select, short_of_departures
from app.schemas.journey import Journey
from tests.otp_fakes import bus_journey, shift, street_journey


def departures(n: int, route: str = "PUN:125", first: str = "08:20") -> list[Journey]:
    """n departures of one pattern, 10 min apart, 40 min ride each."""
    return [
        bus_journey(shift(first, 10 * k), shift(first, 10 * k + 40), route=route) for k in range(n)
    ]


# --------------------------------------------------------------------------- step 1: dedupe


def test_the_same_ride_found_twice_is_kept_once_and_the_better_copy_wins() -> None:
    from_bus_query = bus_journey("08:20", "09:00", walk_m=300, journey_id="a")
    from_mixed_query = bus_journey("08:20", "09:00", walk_m=120, journey_id="b")
    assert dedupe([from_bus_query, from_mixed_query]) == [from_mixed_query]  # less walking


def test_later_departures_are_not_duplicates_of_each_other() -> None:
    first, second = departures(2)
    assert pattern_key(first) == pattern_key(second)
    assert journey_key(first) != journey_key(second)
    assert dedupe([first, second]) == [first, second]


@pytest.mark.parametrize(
    "other",
    [
        bus_journey("08:20", "09:00", board="PUN:A2", trip="PUN:125_0820"),  # other boarding stop
        bus_journey("08:20", "09:00", alight="PUN:B2", trip="PUN:125_0820"),  # other alighting
        bus_journey("08:20", "09:00", route="PUN:148", trip="PUN:125_0820"),  # other route
    ],
)
def test_different_legs_are_neither_duplicates_nor_grouped(other: Journey) -> None:
    base = bus_journey("08:20", "09:00", trip="PUN:125_0820")
    assert len(dedupe([base, other])) == 2
    assert len(group_departures([base, other])) == 2


def test_street_options_dedupe_by_mode() -> None:
    walk1 = street_journey("walk", "08:15", "12:41")
    walk2 = street_journey("walk", "08:15", "12:45")
    cab = street_journey("cab", "08:15", "08:38")
    auto = street_journey("auto", "08:15", "08:38")
    assert dedupe([walk2, cab, walk1, auto]) == [walk1, cab, auto]  # order of first appearance


# --------------------------------------------------------------------------- step 2: grouping


def test_same_legs_later_buses_become_next_departures_of_the_earliest() -> None:
    later_first = list(reversed(departures(3)))  # the order OTP answers in must not matter
    (journey,) = group_departures(later_first)
    assert journey.legs[1].trip_id == "PUN:125_0820"
    assert [nd.model_dump(mode="json") for nd in journey.next_departures] == [
        {"trip_id": "PUN:125_0830", "depart": "2026-11-16T08:30:00+05:30",
         "arrive": "2026-11-16T09:10:00+05:30"},
        {"trip_id": "PUN:125_0840", "depart": "2026-11-16T08:40:00+05:30",
         "arrive": "2026-11-16T09:20:00+05:30"},
    ]  # fmt: skip


def test_only_the_next_three_departures_are_kept() -> None:
    (journey,) = group_departures(departures(6))
    assert [f"{nd.depart:%H:%M}" for nd in journey.next_departures] == ["08:30", "08:40", "08:50"]


def test_next_departure_depart_is_at_the_boarding_stop_and_arrive_at_the_destination() -> None:
    (journey,) = group_departures(departures(2))
    later = departures(2)[1]
    nd = journey.next_departures[0]
    assert nd.depart == later.legs[1].depart  # the bus leaves the stop; the walk began earlier
    assert nd.arrive == later.arrive


def test_a_bus_at_the_same_minute_is_not_a_later_departure() -> None:
    twin = bus_journey("08:20", "09:01", trip="PUN:125_0820_b")  # another trip, same minute
    (journey,) = group_departures([*departures(2), twin])
    assert [nd.trip_id for nd in journey.next_departures] == ["PUN:125_0830"]


def test_street_journeys_pass_through_grouping_unchanged() -> None:
    cab = street_journey("cab", "08:15", "08:38")
    walk = street_journey("walk", "08:15", "12:41")
    assert group_departures([cab, walk]) == [cab, walk]
    assert cab.next_departures == []


def test_grouped_journey_round_trips_through_json() -> None:
    (journey,) = group_departures(departures(4))
    data = journey.model_dump(mode="json", by_alias=True)
    assert len(data["next_departures"]) == 3
    assert all(nd["trip_id"].startswith("PUN:") for nd in data["next_departures"])
    assert Journey.model_validate(data) == journey


# --------------------------------------------------------------------------- select


def many_options(n: int, first_arrival: str = "09:00") -> list[Journey]:
    """n single-departure options on different routes, arriving a minute apart."""
    return [
        bus_journey("08:20", shift(first_arrival, i), route=f"PUN:R{i}", board=f"PUN:S{i}")
        for i in range(n)
    ]


def test_cap_at_30_keeps_the_earliest_arrivals_in_arrival_order() -> None:
    options = many_options(50)
    chosen = select(options)
    assert len(chosen) == 30
    assert [j.arrive for j in chosen] == sorted(j.arrive for j in options)[:30]


def test_street_options_survive_the_cap() -> None:
    walk = street_journey("walk", "08:15", "12:41")  # arrives after every bus option
    chosen = select([*many_options(40), walk])
    assert len(chosen) == 30
    assert chosen[-1] == walk  # kept, and still in arrival order


def test_short_of_departures_names_best_options_with_fewer_than_three() -> None:
    full = group_departures(departures(4))  # 3 next departures
    thin = group_departures(departures(2, route="PUN:148", first="08:21"))  # only 1
    grouped = [*full, *thin]
    assert [j.legs[1].route_id for j in best_transit(grouped)] == ["PUN:125", "PUN:148"]
    assert short_of_departures(grouped) == {pattern_key(thin[0])}


def test_select_needs_room_for_one() -> None:
    with pytest.raises(ValueError):
        select([], max_results=0)
    assert select([]) == []
