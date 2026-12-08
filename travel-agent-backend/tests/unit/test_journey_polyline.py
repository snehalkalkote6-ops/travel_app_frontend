"""Journey polyline from OTP leg geometry (STATUS C6), with straight lines only as the fallback.

OTP is FakeOtp (tests/otp_fakes.py) whose legs carry legGeometry like the real OTP 2 answers;
the encoded strings are made here with the project's own encoder.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.agents import last_mile, route_planner
from app.agents.orchestrator.display import DisplayData, enrich, enrich_all
from app.agents.route_planner.shapes import LegShapes, journey_points, shape_kind
from app.clients.model_client import ModelClient
from app.core.config import MODEL_NAMES, Settings
from app.schemas.common import Mode
from app.schemas.journey import Journey, LegEndpoint
from app.utils.polyline import decode_polyline, encode_polyline, join_points
from tests.otp_fakes import (
    HINJEWADI,
    SWARGATE,
    FakeOtp,
    bus_itinerary,
    parsed_request,
    plan_body,
    street_itinerary,
)

Json = dict[str, Any]

# Google's documented example: three points and their encoding
GOOGLE_POINTS = [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)]
GOOGLE_ENCODED = "_p~iF~ps|U_ulLnnqC_mqNvxq`@"


# --------------------------------------------------------------------------- encoding


def test_encode_matches_googles_example() -> None:
    assert encode_polyline(GOOGLE_POINTS) == GOOGLE_ENCODED


def test_decode_is_the_inverse_of_encode() -> None:
    assert decode_polyline(GOOGLE_ENCODED) == GOOGLE_POINTS
    points = [(18.5913, 73.7389), (18.59181, 73.73829), (18.5018, 73.8636)]
    assert decode_polyline(encode_polyline(points)) == points


@pytest.mark.parametrize("broken", ["_p~iF~ps|U_", "_p~iF~ps|U_ulLnnqC_mqNvxq", "ab\x10c"])
def test_decode_rejects_broken_strings(broken: str) -> None:
    with pytest.raises(ValueError):
        decode_polyline(broken)


def test_join_drops_repeated_joint_points() -> None:
    a = [(18.0, 73.0), (18.1, 73.1)]
    b = [(18.1, 73.1), (18.2, 73.2)]
    assert join_points([a, b]) == [(18.0, 73.0), (18.1, 73.1), (18.2, 73.2)]


# --------------------------------------------------------------------------- OTP fakes with shapes


def with_geometry(itinerary: Json, shapes: list[list[tuple[float, float]] | None]) -> Json:
    """The itinerary with legGeometry on each leg (None = OTP drew no shape for that leg)."""
    for leg, points in zip(itinerary["legs"], shapes, strict=True):
        leg["legGeometry"] = None if points is None else {"points": encode_polyline(points)}
    return itinerary


def leg_line(leg: Json, *via: tuple[float, float]) -> list[tuple[float, float]]:
    """A made-up street path: the leg's own endpoints with `via` points in between."""
    a = (leg["from"]["lat"], leg["from"]["lon"])
    b = (leg["to"]["lat"], leg["to"]["lon"])
    return [a, *via, b]


def bus_trip(geometry: str = "all") -> tuple[Json, list[list[tuple[float, float]]]]:
    """Walk, bus 125, walk; with OTP shapes on every leg ('all'), none, or not on the bus."""
    it = bus_itinerary("08:20", "09:00", board="PUN:A", alight="PUN:B", walk_m=900.0)
    walk1, bus, walk2 = it["legs"]
    lines = [
        leg_line(walk1, (18.5915, 73.7600)),
        leg_line(bus, (18.5600, 73.7800), (18.5550, 73.7950), (18.5520, 73.7990)),
        leg_line(walk2, (18.5300, 73.8400)),
    ]
    chosen: list[list[tuple[float, float]] | None] = {
        "all": list(lines),
        "none": [None, None, None],
        "no_bus": [lines[0], None, lines[2]],
    }[geometry]  # type: ignore[assignment]
    return with_geometry(it, chosen), lines


def plan(fake: FakeOtp, shapes: LegShapes | None, **kw: Any) -> list[Journey]:
    with fake.client() as client:
        return route_planner.run(parsed_request("08:15", **kw), client=client, shapes=shapes)


def bus_journey(journeys: list[Journey]) -> Journey:
    return next(j for j in journeys if any(leg.route_id == "PUN:125" for leg in j.legs))


# --------------------------------------------------------------------------- tests


def test_routing_client_reads_leg_geometry() -> None:
    it, lines = bus_trip("all")
    fake = FakeOtp({"BUS": plan_body([it])})
    with fake.client() as client:
        result = client.plan(HINJEWADI, SWARGATE, ["BUS"])
    legs = result.itineraries[0].legs
    assert [decode_polyline(leg.geometry or "") for leg in legs] == lines
    assert result.itineraries[0].geometry == [leg.geometry for leg in legs]


def test_polyline_is_built_from_otp_leg_geometry() -> None:
    it, lines = bus_trip("all")
    shapes = LegShapes()
    journey = bus_journey(plan(FakeOtp({"BUS": plan_body([it])}), shapes))
    assert len(shapes) == 3  # walk, bus, walk

    shown = enrich(journey, DisplayData(), "en", shapes)
    assert shown.polyline is not None
    assert decode_polyline(shown.polyline) == join_points(lines)
    # the format is unchanged: one encoded string, precision 1e-5, more than the 4 endpoints
    assert len(decode_polyline(shown.polyline)) > 4


def at(end: LegEndpoint) -> tuple[float, float]:
    """A leg endpoint as a (lat, lon) point; these fakes always carry coordinates."""
    assert end.lat is not None and end.lon is not None
    return (end.lat, end.lon)


def test_a_leg_without_geometry_falls_back_to_a_straight_line() -> None:
    it, lines = bus_trip("no_bus")
    shapes = LegShapes()
    journey = bus_journey(plan(FakeOtp({"BUS": plan_body([it])}), shapes))
    bus = journey.legs[1]

    shown = enrich(journey, DisplayData(), "en", shapes)
    straight_bus = [at(bus.from_), at(bus.to)]
    assert decode_polyline(shown.polyline or "") == join_points([lines[0], straight_bus, lines[2]])


def test_without_any_geometry_the_polyline_is_the_old_straight_outline() -> None:
    it, _ = bus_trip("none")
    shapes = LegShapes()
    journey = bus_journey(plan(FakeOtp({"BUS": plan_body([it])}), shapes))
    assert len(shapes) == 0

    shown = enrich(journey, DisplayData(), "en", shapes)
    endpoints = [at(p) for leg in journey.legs for p in (leg.from_, leg.to)]
    assert decode_polyline(shown.polyline or "") == join_points([endpoints])
    # and exactly what display drew before C6 (no shapes book at all)
    assert shown.polyline == enrich(journey, DisplayData(), "en").polyline


def test_broken_otp_geometry_is_ignored_not_fatal() -> None:
    it, _ = bus_trip("all")
    it["legs"][1]["legGeometry"] = {"points": "_p~iF~ps|U_"}  # truncated
    shapes = LegShapes()
    journey = bus_journey(plan(FakeOtp({"BUS": plan_body([it])}), shapes))
    assert len(shapes) == 2  # the two walks; the bus falls back to a straight line
    assert enrich(journey, DisplayData(), "en", shapes).polyline


def test_cab_journey_uses_the_car_route_shape() -> None:
    car = street_itinerary("CAR", "08:16", "08:58", 19000.0)
    line = leg_line(car["legs"][0], (18.57, 73.78), (18.53, 73.83))
    with_geometry(car, [line])
    shapes = LegShapes()
    journeys = plan(FakeOtp({"CAR": plan_body([car])}), shapes, modes=[Mode.cab])
    cab = next(j for j in journeys if str(j.legs[0].mode) == Mode.cab.value)
    assert decode_polyline(enrich(cab, DisplayData(), "en", shapes).polyline or "") == line


def test_auto_leg_follows_the_road_not_the_footpath() -> None:
    """Last-mile's auto version of a long walk is drawn along OTP's CAR route for that ride."""
    it, lines = bus_trip("all")
    walk1 = it["legs"][0]
    road = leg_line(walk1, (18.5800, 73.7500), (18.5700, 73.7700))
    car = with_geometry(street_itinerary("CAR", "08:00", "08:10", 2500.0), [road])
    fake = FakeOtp({"BUS": plan_body([it]), "CAR": plan_body([car])})
    shapes = LegShapes()
    parsed = parsed_request("08:15", modes=[Mode.bus, Mode.walk, Mode.auto])
    models = ModelClient(
        settings=Settings(_env_file=None),
        use_stub=dict.fromkeys(MODEL_NAMES, True),
        transport=httpx.MockTransport(lambda r: httpx.Response(503)),
    )
    with fake.client() as client:
        candidates = route_planner.run(parsed, client=client, shapes=shapes)
        bus_only = [j for j in candidates if any(leg.route_id == "PUN:125" for leg in j.legs)]
        out = last_mile.run(bus_only, parsed, otp=client, models=models, shapes=shapes)
    auto = next(j for j in out if j.journey_id.endswith("auto_first"))
    assert str(auto.legs[0].mode) == Mode.auto.value

    drawn = decode_polyline(enrich_all([auto], DisplayData(), "en", shapes)[0].polyline or "")
    assert drawn[: len(road)] == join_points([road])  # the auto's road, not the walk's path
    assert drawn != join_points(lines)


def test_shape_kinds() -> None:
    assert shape_kind("walk") == "walk"
    assert shape_kind("auto") == shape_kind("cab") == "road"
    assert shape_kind("bus", "PUN:125") == "route:PUN:125"


def test_journey_points_without_a_book_are_the_endpoints() -> None:
    it, _ = bus_trip("all")
    journey = bus_journey(plan(FakeOtp({"BUS": plan_body([it])}), None))
    endpoints = [at(p) for leg in journey.legs for p in (leg.from_, leg.to)]
    assert journey_points(journey) == join_points([endpoints])
