"""Route planner, OTP -> Journey: ID prefixing, timezone conversion, stop positions, modes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.agents.route_planner.convert import prefixed, stop_position, to_journey
from app.clients.routing_client import _parse_itinerary
from app.schemas.common import City, Mode
from app.schemas.journey import Journey
from tests.otp_fakes import (
    DESTINATION,
    HINJEWADI,
    ORIGIN,
    SWARGATE,
    bus_itinerary,
    itinerary,
    otp_leg,
    stop,
    street_itinerary,
)

FIXTURE = (
    Path(__file__).resolve().parents[1] / "fixtures" / "otp" / "plan_bus_hinjewadi_swargate.json"
)


def convert(raw: dict[str, object], vehicle: Mode = Mode.cab) -> Journey:
    return to_journey(
        _parse_itinerary(raw),
        journey_id="j_001",
        city=City.pune,
        origin=HINJEWADI,
        destination=SWARGATE,
        vehicle=vehicle,
    )


# --------------------------------------------------------------------------- real OTP response


def test_real_otp_response_converts_to_the_journey_contract() -> None:
    body = json.loads(FIXTURE.read_text())
    journey = convert(body["data"]["planConnection"]["edges"][0]["node"])
    data = journey.model_dump(mode="json", by_alias=True, exclude_none=True)

    walk, bus = data["legs"]
    assert walk["mode"] == "walk" and walk["leg_id"] == "l1"
    assert walk["from"] == {"name": "Hinjewadi Phase 1", "lat": 18.5913, "lon": 73.7389}
    assert walk["to"]["stop_id"] == "PUN:HINJ_PH1"
    assert bus == {
        "leg_id": "l2",
        "mode": "bus",
        "route_id": "PUN:125",
        "trip_id": "PUN:125_0_0820",
        "from": {"stop_id": "PUN:HINJ_PH1", "lat": 18.5918, "lon": 73.7383,
                 "stop_name": "Hinjewadi Phase 1"},
        "to": {"stop_id": "PUN:SWARGATE", "lat": 18.5018, "lon": 73.8636, "stop_name": "Swargate"},
        "depart": "2026-11-16T08:20:00+05:30",
        "arrive": "2026-11-16T10:06:00+05:30",
        "distance_m": 19273,
        "stop_sequence": 1,
        "stops_total": 12,
        "route_short_name": "125",
    }  # fmt: skip
    assert data["city"] == "pune"
    assert data["transfers"] == 0
    assert data["scheduled_total_min"] == 107.1


# --------------------------------------------------------------------------- IDs


@pytest.mark.parametrize(
    ("gtfs_id", "city", "expected"),
    [
        ("PUN:125", City.pune, "PUN:125"),  # feedId is already the city prefix
        ("1:125", City.pune, "PUN:125"),  # OTP's default feedId is replaced
        ("125", City.pune, "PUN:125"),
        ("MUM:A1", City.mumbai, "MUM:A1"),
        ("feed:NSK_7", City.nashik, "NSK:NSK_7"),
    ],
)
def test_prefixed(gtfs_id: str, city: City, expected: str) -> None:
    assert prefixed(gtfs_id, city) == expected


def test_prefixed_rejects_another_citys_feed() -> None:
    with pytest.raises(ValueError):
        prefixed("MUM:125", City.pune)


def test_every_id_in_a_journey_gets_the_city_prefix() -> None:
    raw = bus_itinerary("08:20", "09:00", route="1:125", trip="1:T9", board="1:A", alight="1:B")
    journey = convert(raw)
    ids = [i for leg in journey.legs for i in leg.prefixed_ids()]
    assert ids and all(i.startswith("PUN:") for i in ids)
    assert journey.legs[1].trip_id == "PUN:T9"


# --------------------------------------------------------------------------- time


def test_otp_times_in_any_offset_leave_as_india_time() -> None:
    raw = itinerary(
        otp_leg("WALK", "2026-11-16T02:45:00Z", "2026-11-16T02:50:00+00:00", ORIGIN, stop("PUN:A")),
        otp_leg("BUS", "2026-11-16T02:50:00Z", "2026-11-16T09:20:00+05:30", stop("PUN:A"),
                DESTINATION, route="PUN:125", trip="PUN:T1", trip_stops=("PUN:A", "PUN:B")),
    )  # fmt: skip
    data = convert(raw).model_dump(mode="json", by_alias=True)
    times = [leg[k] for leg in data["legs"] for k in ("depart", "arrive")]
    assert times == [
        "2026-11-16T08:15:00+05:30",
        "2026-11-16T08:20:00+05:30",
        "2026-11-16T08:20:00+05:30",
        "2026-11-16T09:20:00+05:30",
    ]
    assert data["scheduled_total_min"] == 65.0


# --------------------------------------------------------------------------- stop positions


def test_stop_position() -> None:
    stops = ("A", "B", "C", "D")
    assert stop_position(stops, "B", "D") == (2, 4)
    assert stop_position(stops, "D", "A") is None  # wrong direction
    assert stop_position(stops, "Q", "D") is None
    loop = ("A", "B", "C", "A", "E")
    assert stop_position(loop, "A", "E") == (1, 5)  # first A is followed by E


def test_transit_leg_without_matching_trip_stops_has_no_position() -> None:
    raw = itinerary(
        otp_leg("BUS", "08:20", "09:00", stop("PUN:A"), stop("PUN:B"), route="PUN:125",
                trip="PUN:T1", trip_stops=()),
    )  # fmt: skip
    leg = convert(raw).legs[0]
    assert leg.stop_sequence is None and leg.stops_total is None


# --------------------------------------------------------------------------- modes


def test_car_becomes_cab_or_auto() -> None:
    raw = street_itinerary("CAR", "08:15", "08:38")
    cab, auto = convert(raw, Mode.cab), convert(raw, Mode.auto)
    assert [str(leg.mode) for leg in cab.legs] == ["cab"]
    assert [str(leg.mode) for leg in auto.legs] == ["auto"]
    assert cab.city == "pune"  # road-only journeys still carry the city
    assert cab.legs[0].from_.name == "Hinjewadi Phase 1"
    assert cab.legs[0].to.name == "Swargate"


@pytest.mark.parametrize(
    ("otp", "mode"), [("SUBWAY", "metro"), ("RAIL", "train"), ("TRAM", "metro")]
)
def test_rail_modes(otp: str, mode: str) -> None:
    raw = bus_itinerary("08:20", "09:00", route="PUN:M1", mode=otp)
    assert [str(leg.mode) for leg in convert(raw).legs] == ["walk", mode, "walk"]


def test_transfers_count_transit_legs_minus_one() -> None:
    raw = itinerary(
        otp_leg("WALK", "08:17", "08:20", ORIGIN, stop("PUN:A")),
        otp_leg("BUS", "08:20", "08:50", stop("PUN:A"), stop("PUN:B"), route="PUN:125",
                trip="PUN:T1", trip_stops=("PUN:A", "PUN:B")),
        otp_leg("BUS", "08:55", "09:10", stop("PUN:B"), stop("PUN:C"), route="PUN:148",
                trip="PUN:T2", trip_stops=("PUN:B", "PUN:C")),
        otp_leg("WALK", "09:10", "09:15", stop("PUN:C"), DESTINATION),
    )  # fmt: skip
    journey = convert(raw)
    assert journey.transfers == 1
    assert [leg.leg_id for leg in journey.legs] == ["l1", "l2", "l3", "l4"]


def test_unsupported_mode_is_rejected() -> None:
    with pytest.raises(ValueError, match="FERRY"):
        convert(bus_itinerary("08:20", "09:00", mode="FERRY"))
