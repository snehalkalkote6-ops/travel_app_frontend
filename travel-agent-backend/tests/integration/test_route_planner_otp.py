"""Route planner against the real OTP from docker compose (Pune graph with GTFS).

Skipped when OTP is not reachable: docker compose up -d otp
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest

from app.agents.route_planner import run
from app.agents.route_planner.dedupe import pattern_key
from app.clients.routing_client import RoutingClient
from app.core.errors import UpstreamDownError
from app.schemas.common import IST
from tests.otp_fakes import parsed_request


def next_weekday_0815() -> datetime:
    day = date.today()
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return datetime.combine(day, time(8, 15), tzinfo=IST)


@pytest.fixture
def otp() -> RoutingClient:
    client = RoutingClient(timeout_ms=10_000)
    try:
        client.server_version()
    except UpstreamDownError as exc:
        client.close()
        pytest.skip(f"OTP not reachable: {exc}")
    return client


def test_hinjewadi_to_swargate_on_real_otp(otp: RoutingClient) -> None:
    depart_after = next_weekday_0815()
    with otp:
        journeys = run(parsed_request(depart_after.isoformat()), client=otp)

    assert 1 <= len(journeys) <= 30
    assert [j.journey_id for j in journeys] == [f"j_{n:03d}" for n in range(1, len(journeys) + 1)]
    for journey in journeys:
        assert journey.city == "pune"
        assert journey.depart >= depart_after
        data = journey.model_dump(mode="json", by_alias=True)
        assert all(leg["depart"].endswith("+05:30") for leg in data["legs"])
        for leg in journey.legs:
            assert all(i.startswith("PUN:") for i in leg.prefixed_ids())

    transit = [j for j in journeys if j.transfers == 0 and any(leg.trip_id for leg in j.legs)]
    if not transit:
        pytest.fail("no transit journey: is the GTFS feed in routing/build-config.json?")
    best = transit[0]
    assert len(best.next_departures) == 3  # the next 3 buses after the first one
    first_bus = next(leg for leg in best.legs if leg.trip_id)
    times = [first_bus.depart, *(nd.depart for nd in best.next_departures)]
    assert times == sorted(set(times))
    assert all(nd.trip_id.startswith("PUN:") for nd in best.next_departures)
    patterns = [pattern_key(j) for j in transit]
    assert len(patterns) == len(set(patterns))  # one journey per way of travelling
    assert any(str(j.legs[0].mode) == "cab" for j in journeys)
