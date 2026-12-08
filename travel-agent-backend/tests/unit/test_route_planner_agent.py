"""Route planner run(): mode-set queries, merging, next departures, 30 cap, and OTP failures.

All against FakeOtp (tests/otp_fakes.py): no OpenTripPlanner needed.
"""

from __future__ import annotations

import pytest

from app.agents.route_planner import run
from app.agents.route_planner.agent import RETRY_MESSAGE, plan_queries
from app.core.errors import AppError, UpstreamDownError
from app.schemas.common import Mode, Place
from tests.otp_fakes import (
    FakeOtp,
    bus_itinerary,
    parsed_request,
    plan_body,
    shift,
    street_itinerary,
)

BUS_3 = plan_body([bus_itinerary(shift("08:20", 10 * k), shift("09:00", 10 * k)) for k in range(3)])
ALL_TRANSIT = "BUS+SUBWAY+TRAM+MONORAIL+RAIL"


def default_responses() -> dict[object, dict[str, object]]:
    return {
        "WALK": plan_body([street_itinerary("WALK", "08:15", "12:41", distance=21200.0)]),
        "CAR": plan_body([street_itinerary("CAR", "08:15", "08:38")]),
        "BUS": BUS_3,
        ALL_TRANSIT: BUS_3,  # the mixed search finds the same three buses again
    }


# --------------------------------------------------------------------------- query plan


def test_one_query_per_allowed_mode_set() -> None:
    names = [q.name for q in plan_queries(parsed_request())]
    assert names == ["walk", "bus", "metro", "train", "mixed", "car"]

    with_deadline = plan_queries(parsed_request(arrive_by="10:30"))
    assert with_deadline[-1].name == "arrive_by" and with_deadline[-1].arrive_by

    bus_only = plan_queries(parsed_request(modes=[Mode.bus, Mode.walk]))
    assert [q.name for q in bus_only] == ["walk", "bus"]  # mixed would equal bus: skipped

    cab_only = plan_queries(parsed_request(modes=[Mode.cab]))
    assert [(q.name, q.vehicles) for q in cab_only] == [("car", (Mode.cab,))]


def test_arrive_by_before_depart_after_adds_no_backward_search() -> None:
    assert "arrive_by" not in [q.name for q in plan_queries(parsed_request(arrive_by="08:00"))]


# --------------------------------------------------------------------------- run


def test_run_merges_dedupes_and_numbers_the_candidates() -> None:
    fake = FakeOtp(default_responses())
    journeys = run(parsed_request(), client=fake.client())

    kinds = sorted(fake.kinds())
    assert kinds == sorted(["WALK", "BUS", "SUBWAY+TRAM+MONORAIL", "RAIL", ALL_TRANSIT, "CAR"])
    # every forward search starts at depart_after, in +05:30
    assert {c["dateTime"]["earliestDeparture"] for c in fake.calls} == {"2026-11-16T08:15:00+05:30"}

    modes = [tuple(str(leg.mode) for leg in j.legs) for j in journeys]
    # 3 buses found by two queries: duplicates removed, then grouped into ONE journey
    assert modes.count(("walk", "bus", "walk")) == 1
    assert ("cab",) in modes and ("auto",) in modes and ("walk",) in modes
    assert [j.journey_id for j in journeys] == [f"j_{n:03d}" for n in range(1, 5)]
    assert [j.arrive for j in journeys] == sorted(j.arrive for j in journeys)

    bus = next(j for j in journeys if j.transfers == 0 and len(j.legs) == 3)
    data = bus.model_dump(mode="json", by_alias=True)
    assert data["legs"][1]["route_id"] == "PUN:125"
    assert data["legs"][1]["trip_id"].startswith("PUN:")
    assert (data["legs"][1]["stop_sequence"], data["legs"][1]["stops_total"]) == (2, 5)
    assert all(leg["depart"].endswith("+05:30") for leg in data["legs"])
    assert data["legs"][1]["depart"] == "2026-11-16T08:20:00+05:30"  # the earliest bus
    assert [nd["depart"] for nd in data["next_departures"]] == [
        "2026-11-16T08:30:00+05:30",
        "2026-11-16T08:40:00+05:30",
    ]
    street = [j for j in journeys if len(j.legs) == 1]
    assert all(j.next_departures == [] for j in street)


def test_modes_not_allowed_are_never_queried() -> None:
    fake = FakeOtp(default_responses())
    journeys = run(parsed_request(modes=[Mode.bus, Mode.auto]), client=fake.client())
    assert sorted(fake.kinds()) == ["BUS", "CAR"]
    assert {str(leg.mode) for j in journeys for leg in j.legs} == {"walk", "bus", "auto"}


def test_best_option_with_one_departure_is_topped_up_from_the_next_page() -> None:
    responses: dict[object, dict[str, object]] = {
        "BUS": plan_body([bus_itinerary("08:20", "09:00")], cursor="page2"),
        ("BUS", "page2"): plan_body(
            [bus_itinerary("08:30", "09:10"), bus_itinerary("08:40", "09:20")]
        ),
    }
    fake = FakeOtp(responses)
    journeys = run(parsed_request(modes=[Mode.bus]), client=fake.client())
    assert "BUS after" in fake.kinds()
    assert next(c for c in fake.calls if c.get("after"))["after"] == "page2"
    (journey,) = journeys
    assert f"{journey.legs[1].depart:%H:%M}" == "08:20"
    assert [f"{nd.depart:%H:%M}" for nd in journey.next_departures] == ["08:30", "08:40"]


def test_no_page_request_when_the_best_options_already_have_three_next_departures() -> None:
    four = [bus_itinerary(shift("08:20", 10 * k), shift("09:00", 10 * k)) for k in range(4)]
    fake = FakeOtp({"BUS": plan_body(four, cursor="page2")})
    run(parsed_request(modes=[Mode.bus]), client=fake.client())
    assert "BUS after" not in fake.kinds()


def test_arrive_by_search_runs_backwards_and_never_leaves_before_depart_after() -> None:
    responses: dict[object, dict[str, object]] = {
        "BUS": plan_body([bus_itinerary("08:20", "09:00")]),
        "BUS@arrive": plan_body(
            [
                bus_itinerary("08:05", "08:45"),
                bus_itinerary("09:10", "09:50"),
            ]  # 08:02 walk: too early
        ),
    }
    fake = FakeOtp(responses)
    journeys = run(parsed_request(arrive_by="10:00", modes=[Mode.bus]), client=fake.client())
    backward = next(c for c in fake.calls if "latestArrival" in c["dateTime"])
    assert backward["dateTime"] == {"latestArrival": "2026-11-16T10:00:00+05:30"}
    (journey,) = journeys  # same legs: the 09:10 bus is a next departure of the 08:20 one
    assert f"{journey.legs[1].depart:%H:%M}" == "08:20"
    assert [nd.trip_id for nd in journey.next_departures] == ["PUN:125_0910"]  # 08:05 dropped


def test_cap_of_30_with_many_otp_itineraries() -> None:
    many = [
        bus_itinerary("08:20", shift("09:00", i), route=f"PUN:R{i}", board=f"PUN:S{i}")
        for i in range(40)
    ]
    fake = FakeOtp(
        {"BUS": plan_body(many), "WALK": plan_body([street_itinerary("WALK", "08:15", "12:41")])}
    )
    journeys = run(parsed_request(modes=[Mode.bus, Mode.walk]), client=fake.client())
    assert len(journeys) == 30
    assert journeys[-1].journey_id == "j_030"
    assert any(str(j.legs[0].mode) == "walk" and len(j.legs) == 1 for j in journeys)  # kept
    assert len(run(parsed_request(modes=[Mode.bus]), client=fake.client(), max_results=5)) == 5


def test_no_route_is_an_empty_list_not_an_error() -> None:
    fake = FakeOtp({"BUS": plan_body([], errors=("NO_TRANSIT_CONNECTION",))})
    assert run(parsed_request(modes=[Mode.bus]), client=fake.client()) == []


# --------------------------------------------------------------------------- failures


def test_otp_down_raises_the_fatal_error_with_a_retry_message() -> None:
    with pytest.raises(UpstreamDownError) as caught:
        run(parsed_request(), client=FakeOtp(down=True).client())
    err = caught.value
    assert err.message == RETRY_MESSAGE
    assert (err.code, err.status_code) == ("service_unavailable", 503)
    assert "otp.test" not in err.message  # internal address stays in the log, not the reply


def test_one_failed_query_is_skipped_when_otp_is_up() -> None:
    fake = FakeOtp(default_responses(), fail={"CAR": 500})
    journeys = run(parsed_request(), client=fake.client())
    modes = {str(leg.mode) for j in journeys for leg in j.legs}
    assert "bus" in modes and "cab" not in modes and "auto" not in modes


def test_points_outside_the_cities_are_rejected() -> None:
    delhi = Place(name="Delhi", lat=28.61, lon=77.21)
    with pytest.raises(AppError) as caught:
        run(parsed_request(origin=delhi), client=FakeOtp().client())
    assert caught.value.code == "outside_service_area"
    mumbai = Place(name="CSMT", lat=18.94, lon=72.835)
    with pytest.raises(AppError, match="same city"):
        run(parsed_request(destination=mumbai), client=FakeOtp().client())
