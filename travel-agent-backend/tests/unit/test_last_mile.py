"""Last-mile agent: walk measurement, auto variants over max_walk_m, one batch per model, stub
fallback, accessibility defaults and rules. No OTP, ML server or database needed."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import httpx
import pytest

from app.agents.last_mile import run
from app.agents.last_mile.accessibility import UNKNOWN, classify, segment_key
from app.agents.last_mile.walking import walk_segments
from app.clients.model_client import ModelClient
from app.core.config import Settings
from app.schemas.common import Accessibility, Coordinates, Mode
from app.schemas.journey import Journey
from app.stubs import STUBS
from tests.otp_fakes import FakeOtp, dt, parsed_request, plan_body, street_itinerary, ts

ORIGIN = (18.5913, 73.7389)
STOP_A = (18.5918, 73.7383)
STOP_B = (18.5018, 73.8636)
DEST = (18.5100, 73.8700)
CAR_M = 1500  # the fake OTP's road distance for every auto ride


def journey(
    first_m: int = 300,
    last_m: int = 300,
    *,
    journey_id: str = "j_001",
    next_departures: bool = False,
) -> Journey:
    """Walk origin -> A (08:00-08:10), bus A -> B (08:10-09:00), walk B -> destination."""

    def end(p: tuple[float, float], stop_id: str | None = None) -> dict[str, Any]:
        e: dict[str, Any] = {"lat": p[0], "lon": p[1]}
        e.update({"stop_id": stop_id} if stop_id else {"name": "Point"})
        return e

    data: dict[str, Any] = {
        "journey_id": journey_id,
        "legs": [
            {"leg_id": "l1", "mode": "walk", "from": end(ORIGIN), "to": end(STOP_A, "PUN:A"),
             "depart": ts("08:00"), "arrive": ts("08:10"), "distance_m": first_m},
            {"leg_id": "l2", "mode": "bus", "route_id": "PUN:125", "trip_id": "PUN:T0810",
             "from": end(STOP_A, "PUN:A"), "to": end(STOP_B, "PUN:B"),
             "depart": ts("08:10"), "arrive": ts("09:00"), "distance_m": 15000},
            {"leg_id": "l3", "mode": "walk", "from": end(STOP_B, "PUN:B"), "to": end(DEST),
             "depart": ts("09:00"), "arrive": ts("09:12"), "distance_m": last_m},
        ],
        "transfers": 0,
        "scheduled_total_min": 72,
    }  # fmt: skip
    if next_departures:
        data["next_departures"] = [
            {"trip_id": "PUN:T0820", "depart": ts("08:20"), "arrive": ts("09:22")}
        ]
    return Journey.model_validate(data)


def car_otp() -> FakeOtp:
    return FakeOtp({"CAR": plan_body([street_itinerary("CAR", "08:00", "08:05", CAR_M)])})


def stub_models() -> ModelClient:
    """Stubs answer; the mock transport only skips building a real TLS context (~0.3 s)."""
    return ModelClient(
        settings=Settings(),
        use_stub={"lastmile": True, "fare": True},
        transport=httpx.MockTransport(lambda request: httpx.Response(500)),
    )


def plan(
    journeys: list[Journey],
    *,
    max_walk_m: int | None = None,
    modes: list[Mode] | None = None,
    otp: FakeOtp | None = None,
    models: ModelClient | None = None,
    accessibility: dict[str, Accessibility] | None = None,
) -> list[Journey]:
    request = parsed_request("07:55", modes=modes)
    if max_walk_m is not None:
        request.constraints.max_walk_m = max_walk_m
    return run(
        journeys,
        request,
        otp=(otp or car_otp()).client(),
        models=models or stub_models(),
        accessibility=accessibility,
    )


# --------------------------------------------------------------------------- variants


def test_auto_variant_created_when_the_last_walk_exceeds_max_walk() -> None:
    walk, auto = plan([journey(last_m=1200)])  # default limit 800 m

    assert walk.journey_id == "j_001" and auto.journey_id == "j_001-auto_last"
    assert walk.variants == auto.variants == ["walk_last_mile", "auto_last_mile"]
    assert walk.last_mile is not None and walk.last_mile.mode == "walk"
    assert (walk.last_mile.distance_m, walk.last_mile.duration_min) == (1200, 15.0)  # 80 m/min
    assert [str(leg.mode) for leg in walk.legs] == ["walk", "bus", "walk"]  # untouched

    lm = auto.last_mile
    assert lm is not None and lm.mode == "auto" and lm.distance_m == CAR_M
    assert lm.duration_min == 5.0 and lm.cost_inr > 0 and lm.is_estimate
    assert lm.wait_p50_min > 0 and lm.availability_prob is not None
    leg = auto.legs[2]
    assert str(leg.mode) == "auto" and leg.distance_m == CAR_M
    assert leg.depart == dt("09:00") + timedelta(minutes=lm.wait_p50_min)  # waits at stop B
    assert leg.arrive == leg.depart + timedelta(minutes=5)
    assert auto.scheduled_total_min == round((leg.arrive - dt("08:00")).total_seconds() / 60, 1)
    assert auto.first_mile == walk.first_mile  # the first walk is unchanged


def test_no_variant_when_walks_are_within_the_limit() -> None:
    (only,) = plan([journey(first_m=500, last_m=800)])  # 800 is not over 800
    assert only.variants == ["walk_last_mile"]
    assert only.first_mile is not None and only.first_mile.distance_m == 500
    assert only.last_mile is not None and only.last_mile.mode == "walk"


def test_the_users_max_walk_m_is_the_limit() -> None:
    assert len(plan([journey(last_m=600)])) == 1  # app default 800
    assert len(plan([journey(last_m=600)], max_walk_m=500)) == 2


def test_no_auto_variant_when_autos_are_not_allowed() -> None:
    (only,) = plan([journey(last_m=2000)], modes=[Mode.bus, Mode.walk, Mode.cab])
    assert only.variants == ["walk_last_mile"]


def test_both_walks_too_long_gives_every_combination() -> None:
    out = plan([journey(first_m=1000, last_m=1000)])
    assert [j.journey_id for j in out] == [
        "j_001",
        "j_001-auto_first",
        "j_001-auto_last",
        "j_001-auto_both",
    ]
    tags = ["walk_first_mile", "auto_first_mile", "walk_last_mile", "auto_last_mile"]
    assert all(j.variants == tags for j in out)
    both = out[-1]
    assert [str(leg.mode) for leg in both.legs] == ["auto", "bus", "auto"]
    assert both.first_mile is not None and both.first_mile.mode == "auto"


def test_first_mile_auto_still_catches_the_same_bus() -> None:
    _, auto = plan([journey(first_m=1500)])
    first, bus = auto.legs[0], auto.legs[1]
    assert str(first.mode) == "auto"
    assert first.arrive == dt("08:10") and first.depart == dt("08:05")  # 5 min drive
    assert bus.depart == dt("08:10") and bus.trip_id == "PUN:T0810"
    assert auto.variants == ["walk_first_mile", "auto_first_mile", "walk_last_mile"]


def test_next_departures_arrive_later_or_earlier_with_the_auto() -> None:
    walk, auto = plan([journey(last_m=1200, next_departures=True)])
    delta = auto.arrive - walk.arrive
    assert auto.next_departures[0].arrive == walk.next_departures[0].arrive + delta
    assert auto.next_departures[0].depart == walk.next_departures[0].depart


def test_walk_only_and_cab_journeys_pass_through_unchanged() -> None:
    cab = Journey.model_validate(
        {"journey_id": "j_cab", "city": "pune", "transfers": 0, "scheduled_total_min": 23,
         "legs": [{"leg_id": "l1", "mode": "cab", "from": {"name": "O", "lat": 18.59, "lon": 73.73},
                   "to": {"name": "D", "lat": 18.50, "lon": 73.86}, "depart": ts("08:15"),
                   "arrive": ts("08:38"), "distance_m": 18000}]}
    )  # fmt: skip
    assert plan([cab]) == [cab]


# --------------------------------------------------------------------------- walking


def test_walk_distance_from_the_otp_route_is_reused_without_asking_otp() -> None:
    otp = car_otp()
    plan([journey(first_m=400, last_m=300)], otp=otp)
    assert otp.calls == []  # nothing too long, nothing missing: OTP never asked


def test_a_walk_without_distance_is_routed_with_one_otp_walk_query() -> None:
    otp = FakeOtp({"WALK": plan_body([street_itinerary("WALK", "09:00", "09:13", 1040.0)])})
    (only,) = plan([journey(last_m=0)], otp=otp, max_walk_m=2000)  # B-DEST ~1 km apart
    assert otp.kinds() == ["WALK"]
    assert only.last_mile is not None
    assert (only.last_mile.distance_m, only.last_mile.duration_min) == (1040, 13.0)


def test_no_car_route_falls_back_to_an_estimate() -> None:
    walk, auto = plan([journey(last_m=1200)], otp=FakeOtp(fail={"CAR": 500}))
    lm = auto.last_mile
    assert lm is not None and lm.is_estimate
    assert (lm.distance_m, lm.duration_min) == (1200, 4.0)  # walk distance at 18 km/h


# --------------------------------------------------------------------------- models


def test_one_batch_per_model_for_all_auto_legs() -> None:
    models = stub_models()
    journeys = [
        journey(first_m=1000, last_m=1000, journey_id="j_001"),
        journey(last_m=1500, journey_id="j_002"),
        journey(first_m=900, journey_id="j_003"),
    ]
    out = plan(journeys, models=models)
    assert len(out) == 4 + 2 + 2
    assert [c.model for c in models.calls] == ["lastmile", "fare"]  # one call each
    # identical pickups (same stop, same time) share one item: 2 first-mile + 1 last-mile spots
    assert len(models.calls[0].items) == len(models.calls[1].items) == 2


class FakeMl:
    """httpx handler for MODEL_BASE_URL: answers like the real service (stub maths), or fails."""

    def __init__(self, status: int = 200) -> None:
        self.status = status
        self.posts: list[tuple[str, int]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        model = request.url.path.rsplit("/", 1)[-1]
        items = json.loads(request.content)["items"]
        self.posts.append((model, len(items)))
        if self.status != 200:
            return httpx.Response(self.status, json={"error": "down"})
        return httpx.Response(200, json={"items": STUBS[model](items)})


def remote_models(fake: FakeMl) -> ModelClient:
    return ModelClient(
        settings=Settings(),
        base_url="http://ml.test",
        timeout_ms=1000,
        use_stub={"lastmile": False, "fare": False},
        transport=httpx.MockTransport(fake),
    )


def test_remote_models_get_exactly_one_post_each() -> None:
    fake = FakeMl()
    models = remote_models(fake)
    plan([journey(last_m=1200, journey_id=f"j_{n}") for n in range(5)], models=models)
    assert fake.posts == [("lastmile", 1), ("fare", 1)]  # 5 identical pickups -> 1 item
    assert not any(c.used_stub for c in models.calls)


def test_stub_fallback_when_the_models_are_down() -> None:
    fake = FakeMl(status=503)
    models = remote_models(fake)
    _, auto = plan([journey(last_m=1200)], models=models)
    assert fake.posts == [("lastmile", 1), ("fare", 1)]  # tried once each, then the stub
    assert all(c.used_stub for c in models.calls)
    assert [w for c in models.calls for w in c.warnings] == ["fare_is_estimate"]
    lm = auto.last_mile
    assert lm is not None and lm.is_estimate and lm.cost_inr > 0 and lm.wait_p50_min > 0


# --------------------------------------------------------------------------- accessibility


def test_walks_without_tags_are_marked_unknown_with_safe_defaults() -> None:
    (only,) = plan([journey()])
    assert only.first_mile is not None and only.first_mile.accessibility == UNKNOWN
    assert UNKNOWN.model_dump() == {"step_free": False, "footpath_quality": "fair",
                                    "is_known": False}  # fmt: skip


def test_known_accessibility_is_attached_to_its_walk() -> None:
    j = journey()
    first, last = walk_segments([j])
    good = Accessibility(step_free=True, footpath_quality="good")
    (only,) = plan([j], accessibility={segment_key(*first): good})
    assert only.first_mile is not None and only.first_mile.accessibility == good
    assert only.last_mile is not None and only.last_mile.accessibility == UNKNOWN
    assert last == (
        Coordinates(lat=STOP_B[0], lon=STOP_B[1]),
        Coordinates(lat=DEST[0], lon=DEST[1]),
    )


@pytest.mark.parametrize(
    ("ways", "step_free", "quality"),
    [
        ([{"highway": "footway", "surface": "paving_stones"}], True, "good"),
        ([{"highway": "residential", "sidewalk": "both"}], True, "good"),
        ([{"highway": "residential"}], True, "fair"),
        ([{"highway": "primary", "sidewalk": "no"}], True, "poor"),
        ([{"highway": "footway", "surface": "gravel"}], True, "poor"),
        ([{"highway": "steps"}], False, "good"),  # steps: step_free says it
        ([{"highway": "footway", "kerb": "raised"}], False, "good"),
        ([{"highway": "footway", "step_count": "3"}], False, "good"),
        ([{"highway": "footway"}, {"highway": "primary", "sidewalk": "no"}], True, "poor"),
    ],
)
def test_classify_rules(ways: list[dict[str, str]], step_free: bool, quality: str) -> None:
    result = classify(ways)
    assert (result.step_free, result.footpath_quality, result.is_known) == (
        step_free,
        quality,
        True,
    )


def test_no_ways_near_a_walk_is_unknown() -> None:
    assert classify([]) == UNKNOWN
