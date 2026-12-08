"""Scoring agent: one call per model per batch, inputs as in 10.2, fallbacks and warning codes.

No database (session=None means no headways/holidays) and no ML server: stubs, or a fake ML
server that counts requests.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.agents.scoring import run, score_transit
from app.agents.scoring.inputs import MODELS, DayInfo, ScoringContext, build_batches
from app.clients.model_client import ModelClient
from app.core.config import Settings
from app.data.headways import Gaps
from app.schemas.journey import Journey
from app.stubs import STUBS
from tests.otp_fakes import dt, parsed_request, ts

ORIGIN = {"name": "Origin", "lat": 18.5913, "lon": 73.7389}
DEST = {"name": "Destination", "lat": 18.5100, "lon": 73.8700}


def stop(stop_id: str, lat: float = 18.55) -> dict[str, Any]:
    return {"stop_id": stop_id, "lat": lat, "lon": 73.80}


def leg(lid: str, mode: str, dep: str, arr: str, dist: int, frm: Any, to: Any,
        route: str | None = None, **extra: Any) -> dict[str, Any]:  # fmt: skip
    data = {"leg_id": lid, "mode": mode, "from": frm, "to": to, "depart": ts(dep),
            "arrive": ts(arr), "distance_m": dist, **extra}  # fmt: skip
    if route:
        data.update(route_id=route, trip_id=f"{route}_{dep.replace(':', '')}")
    return data


def journey(jid: str, *legs: dict[str, Any], **extra: Any) -> Journey:
    total = (dt(legs[-1]["arrive"]) - dt(legs[0]["depart"])).total_seconds() / 60
    data = {"journey_id": jid, "city": "pune", "legs": list(legs), "transfers": 0}
    return Journey.model_validate({**data, "scheduled_total_min": total, **extra})


def bus_journey(jid: str = "j_bus", last_walk: int = 160) -> Journey:
    return journey(
        jid,
        leg("l1", "walk", "08:00", "08:10", 800, ORIGIN, stop("PUN:A")),
        leg("l2", "bus", "08:12", "08:42", 15000, stop("PUN:A"), stop("PUN:B", 18.52), "PUN:125",
            stop_sequence=3, stops_total=12),
        leg("l3", "walk", "08:42", "08:44", last_walk, stop("PUN:B", 18.52), DEST),
    )  # fmt: skip


METRO = journey(
    "j_metro",
    leg("l1", "walk", "08:00", "08:06", 480, ORIGIN, stop("PUN:M1")),
    leg("l2", "metro", "08:06", "08:30", 12000, stop("PUN:M1"), stop("PUN:M2", 18.52), "PUN:L1"),
    leg("l3", "walk", "08:30", "08:35", 400, stop("PUN:M2", 18.52), DEST),
)
CAB = journey("j_cab", leg("l1", "cab", "08:15", "08:38", 18000, ORIGIN, DEST))
BUS_AUTO = journey(
    "j_bus-auto_last",
    leg("l1", "walk", "08:00", "08:10", 800, ORIGIN, stop("PUN:A")),
    leg("l2", "bus", "08:12", "08:42", 15000, stop("PUN:A"), stop("PUN:B", 18.52), "PUN:125"),
    leg("l3", "auto", "08:48", "08:54", 1100, stop("PUN:B", 18.52), DEST),
    last_mile={"mode": "auto", "distance_m": 1100, "duration_min": 6, "cost_inr": 35,
               "wait_p50_min": 6, "availability_prob": 0.8, "is_estimate": True},
)  # fmt: skip
ALL = [bus_journey(), METRO, CAB, BUS_AUTO]


def stub_models(**use_stub: bool) -> ModelClient:
    flags = {m: True for m in MODELS} | use_stub
    return ModelClient(
        settings=Settings(),
        use_stub=flags,
        transport=httpx.MockTransport(lambda r: httpx.Response(503)),  # no real TLS setup
    )


class FakeMl:
    """MODEL_BASE_URL stand-in: answers with the stub maths, or fails; counts every POST.

    real=True relabels the answers with a trained model's version; real=False keeps the stubs'
    versions, which is what the `ml` placeholder (deploy/ml_placeholder.py) sends.
    """

    def __init__(self, status: int = 200, *, real: bool = True) -> None:
        self.status = status
        self.real = real
        self.posts: list[tuple[str, int]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        model = request.url.path.rsplit("/", 1)[-1]
        items = json.loads(request.content)["items"]
        self.posts.append((model, len(items)))
        if self.status != 200:
            return httpx.Response(self.status)
        out = STUBS[model](items)
        if self.real:
            for o in out:
                o["model_version"] = f"{model}-v9.0.0-trained"
        return httpx.Response(200, json={"items": out})


def remote_models(fake: FakeMl) -> ModelClient:
    return ModelClient(
        settings=Settings(),
        base_url="http://ml.test",
        timeout_ms=1000,
        use_stub={m: False for m in MODELS},
        transport=httpx.MockTransport(fake),
    )


# --------------------------------------------------------------------------- one call per model


async def test_each_model_is_called_exactly_once_for_all_journeys() -> None:
    models = stub_models()
    many = [bus_journey(f"j_{n}", last_walk=100 + n) for n in range(6)] + ALL
    scored = await run(many, parsed_request("07:55"), models=models)
    assert sorted(c.model for c in models.calls) == sorted(MODELS)
    assert len(scored) == len(many)


async def test_a_real_model_server_gets_one_post_per_model() -> None:
    fake = FakeMl()
    await run(ALL, parsed_request("07:55"), models=remote_models(fake))
    assert sorted(model for model, _ in fake.posts) == sorted(MODELS)


async def test_identical_items_are_sent_once() -> None:
    # two journeys riding the same 08:12 bus from the same stop: one crowd and one delay item
    plan = build_batches([bus_journey("j_a"), bus_journey("j_b", 300)], None, 15, ScoringContext(),
                         lambda c, w: None)  # fmt: skip
    assert len(plan.batches["crowd"].items) == 1
    assert len(plan.batches["delay"].items) == 1
    assert plan.legs[("j_a", "l2")]["crowd"] == plan.legs[("j_b", "l2")]["crowd"]


# --------------------------------------------------------------------------- inputs (10.2)


def test_inputs_follow_the_10_2_table() -> None:
    ctx = ScoringContext(
        gaps={("PUN:125", "PUN:A", dt("08:12")): Gaps(12.0, 10.0)},
        bus_types={"PUN:125": "ac"},
        days={("pune", dt("08:12").date()): DayInfo(is_holiday=False, event_flag="cricket_match")},
    )
    weather = {"rain_mm": 2.0, "temp_c": 24.0}
    plan = build_batches(ALL, dt("09:00"), 15, ctx, lambda city, when: weather)  # type: ignore[arg-type,return-value]
    crowd = plan.batches["crowd"].items
    assert crowd == [
        {"city": "pune", "route_id": "PUN:125", "trip_id": "PUN:125_0812", "stop_id": "PUN:A",
         "stop_sequence": 3, "stops_total": 12, "departure_time": "2026-11-16T08:12:00+05:30",
         "prev_bus_gap_min": 12.0, "next_bus_gap_min": 10.0, "live_delay_min": 0.0,
         "bus_type": "ac", "weather": weather, "is_holiday": False, "event_flag": "cricket_match"},
        {"city": "pune", "route_id": "PUN:125", "trip_id": "PUN:125_0812", "stop_id": "PUN:A",
         "stop_sequence": 1, "stops_total": 2, "departure_time": "2026-11-16T08:12:00+05:30",
         "prev_bus_gap_min": 12.0, "next_bus_gap_min": 10.0, "live_delay_min": 0.0,
         "bus_type": "ac", "weather": weather, "is_holiday": False, "event_flag": "cricket_match"},
    ]  # fmt: skip  # the second bus has no stop position: the neutral mid-route default

    delays = plan.batches["delay"].items
    assert sorted(d["mode"] for d in delays) == ["bus", "bus", "metro"]  # metro: no crowd item
    # same bus, two journeys: slack is per journey, arrive_by 09:00 minus its own arrival
    assert sorted(d["slack_min"] for d in delays if d["mode"] == "bus") == [
        6.0,
        16.0,
    ]  # 08:54, 08:44
    assert {d["scheduled_travel_min"] for d in delays if d["mode"] == "bus"} == {30.0}
    assert next(d for d in delays if d["mode"] == "metro")["from_stop_id"] == "PUN:M1"

    (eta,) = plan.batches["eta"].items[:1]
    assert eta["vehicle"] == "cab" and eta["api_eta_min"] is None and eta["distance_km"] == 18.0
    assert [e["vehicle"] for e in plan.batches["eta"].items] == ["cab", "auto"]

    fares = plan.batches["fare"].items
    assert sorted(f["mode"] for f in fares) == ["bus", "cab", "metro"]  # the auto mile is priced
    assert "fare" not in plan.legs[("j_bus-auto_last", "l3")]

    safety = plan.batches["safety"].items
    stops = {s["entity_id"] for s in safety if s["entity_type"] == "stop"}
    assert stops == {"PUN:A", "PUN:B", "PUN:M1", "PUN:M2"}
    route = next(s for s in safety if s["entity_type"] == "route")
    assert route["polyline"] == [{"lat": 18.5913, "lon": 73.7389}, {"lat": 18.55, "lon": 73.8}]


# --------------------------------------------------------------------------- outputs


async def test_a_paid_leg_with_no_price_at_all_is_unknown_not_rs_0(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R1: the fare model answers 500 AND the fare stub crashes: cost unknown + fare_unknown."""

    def broken_stub(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        raise RuntimeError("fare stub bug")

    monkeypatch.setitem(STUBS, "fare", broken_stub)
    warnings: list[str] = []
    fake = FakeMl(status=500)
    bus, bus_auto = await run(
        [bus_journey(), BUS_AUTO], parsed_request("07:55"), models=remote_models(fake),
        warnings=warnings,
    )  # fmt: skip
    assert "fare_unknown" in warnings
    assert bus.cost_known is False and bus.metrics.cost_is_estimate is True
    assert bus.metrics.total_cost_inr == 0.0  # no priced leg: nothing is invented
    assert bus_auto.cost_known is False
    assert bus_auto.metrics.total_cost_inr == 35.0  # only the priced auto mile
    assert "fare" not in bus.model_versions


async def test_every_journey_is_scored_in_order_with_its_versions_and_factors() -> None:
    scored = await run(ALL, parsed_request("07:55"), models=stub_models())
    assert [s.journey_id for s in scored] == [j.journey_id for j in ALL]
    bus, metro, cab, bus_auto = scored
    assert set(bus.model_versions) == {"crowd", "delay", "fare", "safety"}
    assert metro.model_versions["crowd"] == "rail-crowd-v0.1.0-table"
    assert set(cab.model_versions) == {"eta", "fare", "safety"}
    assert set(bus_auto.model_versions) == {"crowd", "delay", "eta", "fare", "safety"}
    assert bus.metrics.safety_factors and set(bus.metrics.safety_factors) == {
        "lighting", "activity", "police_distance", "user_reports"}  # fmt: skip
    assert cab.metrics.crowd_level == "Low" and cab.metrics.seat_chance == 1.0
    assert bus_auto.metrics.total_cost_inr == bus.metrics.total_cost_inr + 35  # mile added
    assert bus_auto.metrics.cost_is_estimate and not bus.metrics.cost_is_estimate


async def test_warning_codes_for_stubs_rule_tables_and_missing_traffic() -> None:
    warnings: list[str] = ["already_there"]
    await run(ALL, parsed_request("07:55"), models=stub_models(fare=False), warnings=warnings)
    assert warnings[0] == "already_there"
    assert set(warnings[1:]) == {"crowd_is_estimate", "delay_is_estimate", "safety_is_estimate",
                                 "fare_is_estimate", "traffic_unavailable"}  # fmt: skip
    assert len(warnings) == len(set(warnings))  # no duplicates


async def test_a_metro_journey_alone_still_says_crowd_is_an_estimate() -> None:
    fake = FakeMl()
    warnings: list[str] = []
    await run([METRO], parsed_request("07:55"), models=remote_models(fake), warnings=warnings)
    assert "crowd" not in [m for m, _ in fake.posts]  # nothing to send: no bus leg
    assert warnings == ["crowd_is_estimate"]  # the rule table answered


async def test_placeholder_answers_count_as_stub_answers() -> None:
    """B7: the `ml` placeholder serves the stubs over HTTP; their answers are still estimates."""
    fake = FakeMl(real=False)
    warnings: list[str] = []
    await run(ALL, parsed_request("07:55"), models=remote_models(fake), warnings=warnings)
    assert {model for model, _ in fake.posts} >= {"crowd", "delay", "safety", "fare"}
    assert {"crowd_is_estimate", "delay_is_estimate", "safety_is_estimate",
            "fare_is_estimate"} <= set(warnings)  # fmt: skip


async def test_a_trained_models_answers_carry_no_estimate_code() -> None:
    warnings: list[str] = []
    await run(ALL, parsed_request("07:55"), models=remote_models(FakeMl()), warnings=warnings)
    # (crowd_is_estimate stays for the metro journey: the rail rule table answers it)
    assert not {"delay_is_estimate", "safety_is_estimate", "fare_is_estimate"} & set(warnings)


async def test_models_down_fall_back_to_stubs_and_keep_every_journey() -> None:
    fake = FakeMl(status=503)
    warnings: list[str] = []
    scored = await run(ALL, parsed_request("07:55"), models=remote_models(fake), warnings=warnings)
    assert len(scored) == len(ALL)
    assert {"crowd_is_estimate", "delay_is_estimate", "safety_is_estimate",
            "fare_is_estimate", "traffic_unavailable"} <= set(warnings)  # fmt: skip


async def test_even_a_broken_stub_never_drops_a_journey(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        raise RuntimeError("crowd stub broken")

    monkeypatch.setitem(STUBS, "crowd", boom)
    warnings: list[str] = []
    scored = await run(ALL, parsed_request("07:55"), models=stub_models(), warnings=warnings)
    bus = scored[0].metrics
    assert (bus.crowd_level, bus.crowd_score, bus.seat_chance) == ("Medium", 0.5, 0.5)  # neutral
    assert "crowd_is_estimate" in warnings
    assert "crowd" not in scored[0].model_versions


async def test_no_journeys_no_calls() -> None:
    models = stub_models()
    assert await run([], parsed_request("07:55"), models=models) == []
    assert all(len(c.items) == 0 for c in models.calls)


# --------------------------------------------------------------------------- two phases

BUS_AUTO_SAME_BUS = journey(
    "j_bus-auto_last",
    leg("l1", "walk", "08:00", "08:10", 800, ORIGIN, stop("PUN:A")),
    leg("l2", "bus", "08:12", "08:42", 15000, stop("PUN:A"), stop("PUN:B", 18.52), "PUN:125",
        stop_sequence=3, stops_total=12),
    leg("l3", "auto", "08:48", "08:54", 1100, stop("PUN:B", 18.52), DEST),
    last_mile={"mode": "auto", "distance_m": 1100, "duration_min": 6, "cost_inr": 35,
               "wait_p50_min": 6, "availability_prob": 0.8, "is_estimate": True},
)  # fmt: skip


async def test_score_transit_calls_only_crowd_and_delay() -> None:
    models = stub_models()
    transit = await score_transit([bus_journey(), METRO, CAB], parsed_request("07:55"),
                                  models=models)  # fmt: skip
    assert sorted(c.model for c in models.calls) == ["crowd", "delay"]
    assert len(transit.answers["crowd"]) == 1 and len(transit.answers["delay"]) == 2
    assert set(transit.warnings) == {"crowd_is_estimate", "delay_is_estimate"}


async def test_run_reuses_transit_answers_and_asks_only_for_new_items() -> None:
    # the auto variant rides the same bus: same crowd item; its later arrival changes the
    # journey slack, so its delay item is new
    request = parsed_request("07:55", arrive_by="09:30")
    fake = FakeMl(real=False)  # stub versions, so the result equals a stubs-only run
    models = remote_models(fake)
    transit = await score_transit([bus_journey()], request, models=models)
    fake.posts.clear()

    warnings: list[str] = []
    reused = await run([bus_journey(), BUS_AUTO_SAME_BUS], request, models=models,
                       transit=transit, warnings=warnings)  # fmt: skip
    posted = dict(fake.posts)
    assert "crowd" not in posted  # every crowd item was answered in phase 1
    assert posted["delay"] == 1  # only the variant's delay item
    plain = await run([bus_journey(), BUS_AUTO_SAME_BUS], request, models=stub_models())
    assert [s.model_dump() for s in reused] == [s.model_dump() for s in plain]


async def test_transit_warnings_reach_the_final_list() -> None:
    models = stub_models()
    transit = await score_transit([bus_journey()], parsed_request("07:55"), models=models)
    warnings: list[str] = []
    await run([bus_journey()], parsed_request("07:55"), models=models, transit=transit,
              warnings=warnings)  # fmt: skip
    assert "crowd_is_estimate" in warnings and "delay_is_estimate" in warnings
