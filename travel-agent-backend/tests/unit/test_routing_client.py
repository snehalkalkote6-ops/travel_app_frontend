"""RoutingClient: request shape, unit conversion, 'no route' vs 'OTP down' (the one fatal case)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from app.clients.routing_client import GRAPHQL_PATH, SERVER_INFO_PATH, RoutingClient
from app.core.errors import UpstreamDownError
from app.schemas.common import IST, Coordinates

HINJEWADI = Coordinates(lat=18.5913, lon=73.7389)
SWARGATE = Coordinates(lat=18.5018, lon=73.8636)

START = "2025-11-12T09:00:00+05:30"
END_UTC = "2025-11-12T07:00:00Z"  # 12:30 IST, in another offset to prove normalisation


def otp_plan_body(
    itineraries: list[dict[str, Any]], errors: tuple[str, ...] = ()
) -> dict[str, Any]:
    return {
        "data": {
            "planConnection": {
                "routingErrors": [{"code": c, "description": c} for c in errors],
                "edges": [{"node": it} for it in itineraries],
            }
        }
    }


WALK_ITINERARY: dict[str, Any] = {
    "start": START,
    "end": END_UTC,
    "duration": 12_600,
    "walkDistance": 16_800.4,
    "legs": [
        {
            "mode": "WALK",
            "duration": 12_600.0,
            "distance": 16_800.4,
            "start": {"scheduledTime": START},
            "end": {"scheduledTime": END_UTC},
            "from": {"name": "Origin", "lat": 18.5913, "lon": 73.7389},
            "to": {"name": "Destination", "lat": 18.5018, "lon": 73.8636},
            "route": None,
        }
    ],
}

SERVER_INFO = {"version": {"version": "2.11.0-SNAPSHOT"}, "otpSerializationVersionId": "289"}


class FakeOtp:
    """httpx.MockTransport handler: GET /otp/ gives server info, POST the GraphQL `body`."""

    def __init__(self, body: dict[str, Any] | None = None, status: int = 200) -> None:
        self.body = body or otp_plan_body([WALK_ITINERARY])
        self.status = status
        self.requests: list[dict[str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            assert request.url.path == SERVER_INFO_PATH
            return httpx.Response(self.status, json=SERVER_INFO)
        assert request.method == "POST"
        assert request.url.path == GRAPHQL_PATH
        self.requests.append(json.loads(request.content))
        return httpx.Response(self.status, json=self.body)

    @property
    def variables(self) -> dict[str, Any]:
        return dict(self.requests[-1]["variables"])


def client(handler: Any) -> RoutingClient:
    return RoutingClient(
        base_url="http://otp.test", timeout_ms=1000, transport=httpx.MockTransport(handler)
    )


def test_plan_sends_locations_and_street_modes() -> None:
    fake = FakeOtp()
    client(fake).plan(HINJEWADI, SWARGATE, ["walk", "CAR", "walk"], num_itineraries=2)
    v = fake.variables
    assert v["origin"] == {"location": {"coordinate": {"latitude": 18.5913, "longitude": 73.7389}}}
    assert v["destination"]["location"]["coordinate"] == {"latitude": 18.5018, "longitude": 73.8636}
    assert v["modes"] == {"direct": ["WALK", "CAR"], "directOnly": True}  # upper-cased, de-duped
    assert v["first"] == 2
    assert "dateTime" not in v  # no time given = leave now
    assert "planConnection" in fake.requests[-1]["query"]


def test_plan_sends_transit_modes_through_the_transit_search() -> None:
    fake = FakeOtp(otp_plan_body([]))
    client(fake).plan(HINJEWADI, SWARGATE, ["BUS", "SUBWAY"])
    assert fake.variables["modes"] == {
        "transit": {"transit": [{"mode": "BUS"}, {"mode": "SUBWAY"}]},
        "transitOnly": True,
    }


def test_plan_converts_units_and_times_to_ist() -> None:
    result = client(FakeOtp()).plan(HINJEWADI, SWARGATE, ["WALK"])
    assert result.modes == ("WALK",)
    assert result.routing_errors == []
    best = result.fastest
    assert best is not None
    assert best.duration_min == 210.0
    assert best.walk_distance_m == 16_800
    assert best.distance_m == 16_800
    assert best.modes == ["WALK"]
    assert best.start_time.isoformat() == "2025-11-12T09:00:00+05:30"
    assert best.end_time.isoformat() == "2025-11-12T12:30:00+05:30"
    leg = best.legs[0]
    assert (leg.mode, leg.from_name, leg.to_name) == ("WALK", "Origin", "Destination")
    assert leg.end_time == best.end_time
    assert leg.to_coords == SWARGATE
    assert leg.route_id is None and leg.route_name is None


def test_depart_at_and_arrive_by_are_sent_as_ist_offset_datetimes() -> None:
    fake = FakeOtp()
    c = client(fake)
    c.plan(HINJEWADI, SWARGATE, ["CAR"], depart_at=datetime(2026, 11, 10, 3, 30, tzinfo=UTC))
    assert fake.variables["dateTime"] == {"earliestDeparture": "2026-11-10T09:00:00+05:30"}
    c.plan(HINJEWADI, SWARGATE, ["CAR"], arrive_by=datetime(2026, 11, 10, 18, 0, tzinfo=IST))
    assert fake.variables["dateTime"] == {"latestArrival": "2026-11-10T18:00:00+05:30"}


def test_transit_pseudo_mode_allows_every_transit_mode() -> None:
    fake = FakeOtp(otp_plan_body([]))
    client(fake).plan(HINJEWADI, SWARGATE, ["transit", "BUS"])
    assert fake.variables["modes"] == {"transitOnly": True}  # no per-mode list = all modes
    with pytest.raises(ValueError, match="two calls"):
        client(fake).plan(HINJEWADI, SWARGATE, ["TRANSIT", "WALK"])


def test_plan_rejects_bad_arguments() -> None:
    c = client(FakeOtp())
    with pytest.raises(ValueError):
        c.plan(HINJEWADI, SWARGATE, [])
    with pytest.raises(ValueError):
        c.plan(HINJEWADI, SWARGATE, ["TELEPORT"])
    with pytest.raises(ValueError, match="two calls"):
        c.plan(HINJEWADI, SWARGATE, ["WALK", "BUS"])
    with pytest.raises(ValueError, match="timezone-aware"):
        c.plan(HINJEWADI, SWARGATE, ["WALK"], depart_at=datetime(2026, 11, 10, 9, 0))
    with pytest.raises(ValueError, match="not both"):
        c.plan(
            HINJEWADI,
            SWARGATE,
            ["WALK"],
            depart_at=datetime(2026, 11, 10, 9, 0, tzinfo=IST),
            arrive_by=datetime(2026, 11, 10, 9, 0, tzinfo=IST),
        )


def test_no_route_is_not_an_outage() -> None:
    fake = FakeOtp(otp_plan_body([], ("NO_TRANSIT_CONNECTION",)))
    result = client(fake).plan(HINJEWADI, SWARGATE, ["BUS"])
    assert result.itineraries == []
    assert result.fastest is None
    assert result.routing_errors == ["NO_TRANSIT_CONNECTION"]


def test_connection_error_timeout_and_http_error_are_otp_down() -> None:
    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    with pytest.raises(UpstreamDownError, match="unreachable"):
        client(refused).plan(HINJEWADI, SWARGATE)
    with pytest.raises(UpstreamDownError, match="unreachable"):
        client(slow).plan(HINJEWADI, SWARGATE)
    with pytest.raises(UpstreamDownError):
        client(FakeOtp({"error": "boom"}, status=500)).plan(HINJEWADI, SWARGATE)
    with pytest.raises(UpstreamDownError, match="unreachable"):
        client(refused).server_version()


def test_graphql_errors_and_bad_bodies_are_otp_down() -> None:
    with pytest.raises(UpstreamDownError, match="GraphQL error"):
        client(FakeOtp({"errors": [{"message": "Validation error"}]})).plan(HINJEWADI, SWARGATE)
    with pytest.raises(UpstreamDownError, match="no data"):
        client(FakeOtp({"nothing": True})).plan(HINJEWADI, SWARGATE)

    def not_json(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>Service Unavailable</html>")

    with pytest.raises(UpstreamDownError, match="non-JSON"):
        client(not_json).plan(HINJEWADI, SWARGATE)


def test_server_version_reads_the_rest_root() -> None:
    assert client(FakeOtp()).server_version() == "2.11.0-SNAPSHOT (ser.ver.id 289)"
