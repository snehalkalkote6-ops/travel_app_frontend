"""Stage 1+ test suite for schemas, ML stubs, and ModelClient."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agents import (
    conversation,
    decision,
    last_mile,
    next_bus,
    orchestrator,
    route_planner,
    scoring,
)
from app.agents.conversation import ASRClient, LLMParseClient
from app.agents.decision import LLMExplainClient
from app.agents.last_mile import OSMWalkingProvider
from app.agents.next_bus import HTTPLiveDepartureProvider
from app.agents.route_planner import OTPRoutingProvider
from app.feedback import (
    FeedbackAndMonitoringService,
    FeedbackStorageError,
    MonitoringConfig,
    SQLiteFeedbackRepository,
)
from app.main import create_app
from app.model_client import MODEL_NAMES, ModelClient
from app.sample_data import geocode_place, infer_city
from app.schemas import (
    BusOptionAdvice,
    Constraints,
    ConversationInput,
    Coords,
    CrowdFeedback,
    DecisionInput,
    Journey,
    JourneyMetrics,
    LastMileInput,
    Leg,
    LocationPoint,
    NextBusWhatIfInput,
    ParsedRequest,
    PlanRequest,
    RoutePlannerInput,
    ScoredJourney,
    ScoringInput,
    UserDefaults,
    Weights,
    export_contract_schemas,
    generate_contract_schemas,
)
from app.stubs import STUBS

# ---------------------------------------------------------------------------
# Stage 1: Schemas, JSON Contract Export, Stubs, and ModelClient
# ---------------------------------------------------------------------------


def test_weights_normalize_to_one() -> None:
    w = Weights(time=2, cost=2, safety=1, crowd=1, walk=2, on_time=2)
    total = w.time + w.cost + w.safety + w.crowd + w.walk + w.on_time
    assert abs(total - 1.0) < 1e-5


def test_shared_contracts_roundtrip_and_schema_export(tmp_path: Path) -> None:
    parsed = ParsedRequest(
        request_id="r_8f21",
        language="en",
        origin={"name": "Hinjewadi Phase 1", "lat": 18.5913, "lon": 73.7389},
        destination={"name": "COEP", "lat": 18.5293, "lon": 73.8568},
        depart_after="2026-11-10T07:40:00+05:30",
        constraints={
            "max_cost_inr": 100,
            "arrive_by": "2026-11-10T09:00:00+05:30",
            "max_walk_m": 500,
            "min_p_on_time": 0.7,
            "modes_allowed": ["bus", "metro", "train", "auto", "cab"],
        },
        weights={"time": 0.20, "cost": 0.25, "safety": 0.10, "crowd": 0.15, "walk": 0.20, "on_time": 0.10},
        needs_clarification=False,
        confidence=0.9,
    )
    assert parsed.origin is not None and parsed.origin.name == "Hinjewadi Phase 1"

    journey = Journey(
        journey_id="j_001",
        city="pune",
        legs=[
            {
                "leg_id": "l1",
                "mode": "walk",
                "from": {"name": "Origin", "lat": 18.5913, "lon": 73.7389},
                "to": {"stop_id": "PUN:S_2231"},
                "depart": "2026-11-10T08:00:00+05:30",
                "arrive": "2026-11-10T08:05:00+05:30",
                "distance_m": 350,
            },
            {
                "leg_id": "l2",
                "mode": "bus",
                "route_id": "PUN:125",
                "trip_id": "PUN:125_0810_01",
                "from": {"stop_id": "PUN:S_2231"},
                "to": {"stop_id": "PUN:S_3302"},
                "depart": "2026-11-10T08:10:00+05:30",
                "arrive": "2026-11-10T08:48:00+05:30",
                "distance_m": 15200,
                "stop_sequence": 12,
                "stops_total": 30,
            },
        ],
        transfers=0,
        scheduled_total_min=48,
    )
    assert journey.legs[1].from_loc.stop_id == "PUN:S_2231"

    scored = ScoredJourney(
        journey_id="j_001",
        metrics={
            "time_min_p50": 46,
            "time_min_p90": 58,
            "p_on_time": 0.88,
            "total_cost_inr": 35,
            "cost_is_estimate": False,
            "crowd_level": "Medium",
            "crowd_score": 0.55,
            "seat_chance": 0.4,
            "safety_score": 0.72,
            "walk_m": 350,
            "accessibility": {"step_free": True, "footpath_quality": "good"},
        },
        model_versions={
            "crowd": "crowd-v0.1.0-stub",
            "delay": "delay-v0.1.0-stub",
            "safety": "safety-v0.1.0-stub",
            "fare": "fare-v1-rto-stub",
        },
    )
    assert scored.metrics.p_on_time == 0.88

    schemas = generate_contract_schemas()
    assert "agents/parsed_request" in schemas
    assert "models/crowd.output" in schemas

    written = export_contract_schemas(tmp_path)
    assert len(written) == len(schemas)
    parsed_schema = json.loads((tmp_path / "agents/parsed_request.json").read_text(encoding="utf-8"))
    assert "properties" in parsed_schema


def test_all_seven_stubs_via_model_client() -> None:
    client = ModelClient(use_stub_overrides={m: True for m in MODEL_NAMES})

    crowd_out = client.predict(
        "crowd",
        [
            {
                "route_id": "PUN:125",
                "trip_id": "PUN:125_0810_01",
                "stop_id": "PUN:S_2231",
                "city": "pune",
                "mode": "bus",
                "depart_time": "2026-11-10T08:10:00+05:30",
                "stop_sequence": 12,
                "stops_total": 30,
                "prev_bus_gap_min": 9,
            }
        ],
    )
    assert crowd_out[0]["crowd_level"] in ("Low", "Medium", "High")
    assert "model_version" in crowd_out[0]

    delay_out = client.predict(
        "delay",
        [
            {
                "route_id": "PUN:125",
                "trip_id": "PUN:125_0810_01",
                "city": "pune",
                "mode": "bus",
                "scheduled_duration_min": 38,
                "depart_time": "2026-11-10T08:10:00+05:30",
            }
        ],
    )
    assert delay_out[0]["duration_p90_min"] >= delay_out[0]["duration_p50_min"]

    eta_out = client.predict(
        "eta",
        [
            {
                "city": "mumbai",
                "mode": "cab",
                "origin": {"lat": 19.076, "lon": 72.8777},
                "destination": {"lat": 19.0176, "lon": 72.8562},
                "distance_m": 8500,
                "depart_time": "2026-11-10T09:00:00+05:30",
            }
        ],
    )
    assert eta_out[0]["duration_p50_min"] > 0

    safety_out = client.predict(
        "safety",
        [
            {
                "city": "nashik",
                "mode": "walk",
                "stop_ids": ["NSK:S_101"],
                "polyline_coords": [{"lat": 19.9975, "lon": 73.7898}],
                "time": "2026-11-10T21:00:00+05:30",
                "night_mode": True,
            }
        ],
    )
    assert 0.0 <= safety_out[0]["safety_score"] <= 1.0

    lastmile_out = client.predict(
        "lastmile",
        [
            {
                "city": "pune",
                "origin": {"lat": 18.5913, "lon": 73.7389},
                "destination": {"lat": 18.5890, "lon": 73.7420},
                "stop_id": "PUN:S_2231",
                "distance_m": 350,
                "time": "2026-11-10T08:00:00+05:30",
                "leg_type": "first_mile",
            }
        ],
    )
    assert lastmile_out[0]["walk_duration_min"] > 0

    fare_out = client.predict(
        "fare",
        [
            {
                "city": "pune",
                "mode": "bus",
                "distance_m": 15200,
                "route_id": "PUN:125",
            }
        ],
    )
    assert fare_out[0]["fare_inr"] == 30.0

    rank_out = client.predict(
        "rank",
        [
            {
                "journey_id": "j_001",
                "user_id": "u_102",
                "base_score": 0.81,
                "metrics": {"total_cost_inr": 35},
                "weights": {"cost": 0.25},
            }
        ],
    )
    assert rank_out[0]["personalized_score"] == 0.81
    assert set(STUBS.keys()) == set(MODEL_NAMES)


def test_model_client_remote_switch_and_fallback() -> None:
    # 1. Valid remote response when USE_STUB_FARE=false
    def ok_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/predict/fare"
        return httpx.Response(
            200,
            json={"items": [{"fare_inr": 42.0, "is_estimate": False, "model_version": "fare-v2-live"}]},
        )

    client_ok = ModelClient(
        use_stub_overrides={"fare": False},
        http_client=httpx.Client(transport=httpx.MockTransport(ok_handler)),
    )
    out, warnings = client_ok.predict_with_warnings(
        "fare", [{"city": "pune", "mode": "bus", "distance_m": 15200}]
    )
    assert warnings == []
    assert out[0]["fare_inr"] == 42.0
    assert out[0]["model_version"] == "fare-v2-live"

    # 2. Remote failure / invalid schema triggers automatic stub fallback + warning
    def bad_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"detail": "model down"})

    client_fail = ModelClient(
        use_stub_overrides={"fare": False},
        http_client=httpx.Client(transport=httpx.MockTransport(bad_handler)),
    )
    fallback_out, fallback_warnings = client_fail.predict_with_warnings(
        "fare", [{"city": "pune", "mode": "bus", "distance_m": 15200}]
    )
    assert fallback_warnings == ["fare_endpoint_fallback_stub"]
    assert fallback_out[0]["model_version"] == "fare-v1-rto-stub"


# ---------------------------------------------------------------------------
# Stage 2: Sample Data, Conversation, Route Planner & Last-Mile Agents
# ---------------------------------------------------------------------------


def test_conversation_english_constraints_and_defaults() -> None:
    req = ConversationInput(
        request_id="r_8f21",
        input_type="text",
        text="I have Rs 100, need to reach college by 9 AM, and don't want to walk much",
        language_hint="en",
        user_location=Coords(lat=18.5913, lon=73.7389),
        now="2026-11-10T07:40:00+05:30",
    )
    parsed = conversation.run(req)
    assert parsed.needs_clarification is False
    assert parsed.language == "en"
    assert parsed.origin is not None and parsed.origin.lat == 18.5913
    assert parsed.destination is not None and parsed.destination.name == "COEP"
    assert parsed.constraints.max_cost_inr == 100.0
    assert parsed.constraints.arrive_by is not None
    assert parsed.constraints.arrive_by.hour == 9 and parsed.constraints.arrive_by.minute == 0
    assert parsed.constraints.max_walk_m == 500
    assert parsed.weights.walk >= 0.25


def test_conversation_hindi_marathi_mixed_and_no_invented_limits() -> None:
    # Marathi query without budget -> max_cost_inr must stay None
    mr_req = ConversationInput(
        request_id="r_mr1",
        text="मला शिवाजीनगर ते दगडूशेठ जवळ 9 वाजेपर्यंत पोहोचायचे आहे, जास्त चालायचे नाही",
        language_hint="mr",
        now="2026-11-10T07:40:00+05:30",
    )
    mr_parsed = conversation.run(mr_req)
    assert mr_parsed.needs_clarification is False
    assert mr_parsed.language == "mr"
    assert mr_parsed.origin is not None and mr_parsed.origin.name == "Shivajinagar"
    assert mr_parsed.destination is not None and "Dagdusheth" in (mr_parsed.destination.name or "")
    assert mr_parsed.constraints.max_cost_inr is None
    assert mr_parsed.constraints.max_walk_m == 500

    # Hindi query with budget and mode preference
    hi_req = ConversationInput(
        request_id="r_hi1",
        text="अंधेरी से दादर 80 रुपये में जल्दी जाना है",
        language_hint="hi",
        now="2026-11-10T08:00:00+05:30",
    )
    hi_parsed = conversation.run(hi_req)
    assert hi_parsed.needs_clarification is False
    assert hi_parsed.language == "hi"
    assert hi_parsed.origin is not None and hi_parsed.origin.name == "Andheri"
    assert hi_parsed.destination is not None and hi_parsed.destination.name == "Dadar"
    assert hi_parsed.constraints.max_cost_inr == 80.0
    assert hi_parsed.constraints.arrive_by is None

    # Mixed-language query in Nashik
    mix_req = ConversationInput(
        request_id="r_mix1",
        text="CBS se College Road jana hai under Rs 60, no cab",
        now="2026-11-10T08:15:00+05:30",
    )
    mix_parsed = conversation.run(mix_req)
    assert mix_parsed.needs_clarification is False
    assert mix_parsed.origin is not None and mix_parsed.origin.name == "CBS Nashik"
    assert mix_parsed.destination is not None and mix_parsed.destination.name == "College Road Nashik"
    assert mix_parsed.constraints.max_cost_inr == 60.0
    assert "cab" not in mix_parsed.constraints.modes_allowed


def test_conversation_clarification_when_missing_origin_or_destination() -> None:
    missing_dest = conversation.run(
        ConversationInput(
            request_id="r_c1",
            text="I need a bus under Rs 50",
            user_location=Coords(lat=18.5913, lon=73.7389),
            now="2026-11-10T07:40:00+05:30",
        )
    )
    assert missing_dest.needs_clarification is True
    assert missing_dest.clarification_question is not None

    missing_origin = conversation.run(
        ConversationInput(
            request_id="r_c2",
            text="Take me to COEP",
            user_location=None,
            now="2026-11-10T07:40:00+05:30",
        )
    )
    assert missing_origin.needs_clarification is True
    assert missing_origin.clarification_question is not None


def test_route_planner_all_three_cities_mixed_and_dedupe() -> None:
    # Pune: Hinjewadi Phase 1 -> COEP
    pune_out = route_planner.run(
        RoutePlannerInput(
            origin=Coords(lat=18.5913, lon=73.7389),
            destination=Coords(lat=18.5293, lon=73.8568),
            depart_after="2026-11-10T07:40:00+05:30",
        )
    )
    assert pune_out.candidates
    assert all(j.city == "pune" and j.is_simulated for j in pune_out.candidates)
    pun125 = [j for j in pune_out.candidates if any(leg.route_id == "PUN:125" for leg in j.legs)]
    assert len(pun125) >= 3
    assert any(j.transfers >= 1 for j in pune_out.candidates)  # mixed-mode journey exists

    # Mumbai: Andheri -> CSMT
    mum_out = route_planner.run(
        RoutePlannerInput(
            origin=Coords(lat=19.1197, lon=72.8464),
            destination=Coords(lat=18.9398, lon=72.8355),
            depart_after="2026-11-10T08:00:00+05:30",
        )
    )
    assert infer_city(Coords(lat=19.1197, lon=72.8464)) == "mumbai"
    assert any(leg.mode == "train" for j in mum_out.candidates for leg in j.legs)
    assert any(leg.mode == "metro" for j in mum_out.candidates for leg in j.legs)

    # Nashik: CBS -> Nashik Road
    nsk_out = route_planner.run(
        RoutePlannerInput(
            origin=Coords(lat=19.9975, lon=73.7898),
            destination=Coords(lat=19.9537, lon=73.8396),
            depart_after="2026-11-10T08:00:00+05:30",
        )
    )
    assert all(j.city == "nashik" for j in nsk_out.candidates)
    assert any(leg.route_id == "NSK:CITILINC_101" for j in nsk_out.candidates for leg in j.legs)

    # Duplicate removal
    dup = pune_out.candidates[0].model_copy(deep=True)
    dup.journey_id = "j_dup"
    deduped = route_planner.dedupe_journeys([pune_out.candidates[0], dup])
    assert len(deduped) == 1


def test_last_mile_creates_walk_and_auto_variants_with_accessibility() -> None:
    pune_out = route_planner.run(
        RoutePlannerInput(
            origin=Coords(lat=18.5913, lon=73.7389),
            destination=Coords(lat=18.5164, lon=73.8561),
            depart_after="2026-11-10T07:40:00+05:30",
        )
    )
    # Tight walk constraint (500 m) forces auto alternatives on routes with >500m total walk
    enriched, warnings = last_mile.run_with_warnings(
        LastMileInput(
            candidates=pune_out.candidates,
            time="2026-11-10T07:40:00+05:30",
            max_walk_m=500,
        ),
        model_client=ModelClient(),
    )
    assert warnings == []
    assert len(enriched) > len(pune_out.candidates)
    auto_variants = [j for j in enriched if j.journey_id.endswith("_auto")]
    assert len(auto_variants) >= 1
    sample_auto = auto_variants[0]
    assert (sample_auto.last_mile and sample_auto.last_mile.mode == "auto") or (
        sample_auto.first_mile and sample_auto.first_mile.mode == "auto"
    )
    assert any("auto_last_mile" in j.variants or "auto_first_mile" in j.variants for j in auto_variants)
    # Accessibility info populated on walk/auto endpoints
    transit_walk_leg_j = next(j for j in enriched if j.first_mile is not None)
    assert transit_walk_leg_j.first_mile is not None
    assert transit_walk_leg_j.first_mile.accessibility is not None
    assert isinstance(transit_walk_leg_j.first_mile.accessibility.step_free, bool)
    # Direct journey check (walk/auto/cab) also validates clean Leg typing
    assert any(isinstance(j.legs[0], Leg) for j in enriched)


# ---------------------------------------------------------------------------
# Stage 3: Scoring, Next-Bus & What-If, and Decision & Explanation Agents
# ---------------------------------------------------------------------------


def test_scoring_metrics_versions_and_model_fallback() -> None:
    pune_out = route_planner.run(
        RoutePlannerInput(
            origin=Coords(lat=18.5913, lon=73.7389),
            destination=Coords(lat=18.5293, lon=73.8568),
            depart_after="2026-11-10T07:40:00+05:30",
        )
    )
    enriched = last_mile.run(
        LastMileInput(
            candidates=pune_out.candidates,
            time="2026-11-10T07:40:00+05:30",
            max_walk_m=500,
        )
    )

    # Simulate remote safety model failing (500) -> must fallback to stub, keep all journeys, and warn
    def failing_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "safety down"})

    client = ModelClient(
        use_stub_overrides={"safety": False},
        http_client=httpx.Client(transport=httpx.MockTransport(failing_handler)),
    )
    scored, warnings = scoring.run_with_warnings(
        ScoringInput(
            journeys=enriched,
            constraints=Constraints(max_cost_inr=100, arrive_by="2026-11-10T09:00:00+05:30", max_walk_m=500),
            now="2026-11-10T07:40:00+05:30",
            night_mode=False,
        ),
        model_client=client,
    )
    assert len(scored) == len(enriched)
    assert "safety_endpoint_fallback_stub" in warnings
    assert "crowd_is_estimate" in warnings

    sample = scored[0]
    assert sample.metrics.time_min_p90 >= sample.metrics.time_min_p50 > 0
    assert 0.0 <= sample.metrics.p_on_time <= 1.0
    assert 0.0 <= sample.metrics.crowd_score <= 1.0
    assert 0.0 <= sample.metrics.safety_score <= 1.0
    assert 0.0 <= sample.metrics.seat_chance <= 1.0
    assert sample.metrics.walk_m >= 0
    assert "safety" in sample.model_versions
    assert sample.model_versions["safety"] == "safety-v0.1.0-stub"

    # Auto/cab journeys mark cost_is_estimate = True
    cab_j = next(j for j in enriched if len(j.legs) == 1 and j.legs[0].mode == "cab")
    cab_scored = next(sj for sj in scored if sj.journey_id == cab_j.journey_id)
    assert cab_scored.metrics.cost_is_estimate is True
    assert cab_scored.metrics.total_cost_inr > 100.0


def test_next_bus_rule_and_what_if_scenarios() -> None:
    buses = [
        BusOptionAdvice(trip_id="PUN:125_0810_01", arrives_in_min=3, crowd_level="High", seat_chance=0.05),
        BusOptionAdvice(trip_id="PUN:125_0819_01", arrives_in_min=9, crowd_level="Medium", seat_chance=0.60),
    ]
    # Wait triggered when bus1 High, bus2 lower crowd, extra_wait <= 10, p_on_time >= 0.7, crowd weight >= 0.12
    wait_adv = next_bus.evaluate_next_bus_rule(
        buses=buses,
        extra_wait_min=6.0,
        max_extra_wait_min=10,
        p_on_time_if_wait=0.90,
        min_p_on_time=0.70,
        crowd_weight=0.15,
        has_live_positions=True,
    )
    assert wait_adv.decision == "wait"
    assert wait_adv.extra_wait_min == 6.0
    assert wait_adv.reason_code == "next_bus_less_crowded"

    # take_now when user cares very little about crowd (crowd_weight < 0.12)
    now_adv = next_bus.evaluate_next_bus_rule(
        buses=buses,
        extra_wait_min=6.0,
        max_extra_wait_min=10,
        p_on_time_if_wait=0.90,
        min_p_on_time=0.70,
        crowd_weight=0.05,
        has_live_positions=False,
    )
    assert now_adv.decision == "take_now"
    assert now_adv.reason_code == "estimate_from_schedule"

    # Full Agent 6 run on Pune simulated routes
    pune_out = route_planner.run(
        RoutePlannerInput(
            origin=Coords(lat=18.5913, lon=73.7389),
            destination=Coords(lat=18.5293, lon=73.8568),
            depart_after="2026-11-10T07:40:00+05:30",
        )
    )
    scored = scoring.run(
        ScoringInput(
            journeys=pune_out.candidates,
            constraints=Constraints(max_cost_inr=100, arrive_by="2026-11-10T09:00:00+05:30"),
            now="2026-11-10T07:40:00+05:30",
        )
    )
    nb_out = next_bus.run(
        NextBusWhatIfInput(
            top_journeys=scored,
            journeys=pune_out.candidates,
            now="2026-11-10T07:40:00+05:30",
            constraints=Constraints(max_cost_inr=100, arrive_by="2026-11-10T09:00:00+05:30"),
            weights=Weights(),
        )
    )
    assert nb_out.next_bus_advice is not None
    assert len(nb_out.next_bus_advice.buses) >= 3
    assert nb_out.next_bus_advice.reason_code == "estimate_from_schedule"
    labels = [w.label for w in nb_out.what_if]
    assert labels == ["Leave now", "Leave +20 min", "Peak hour", "After-peak"]
    assert nb_out.latest_safe_departure is not None


def test_decision_filter_pareto_ranking_and_multilingual_explanations() -> None:
    def make_sj(
        jid: str,
        time_p50: float,
        cost: float,
        walk: int,
        p_ot: float,
        crowd: float = 0.4,
        safety: float = 0.8,
    ) -> ScoredJourney:
        return ScoredJourney(
            journey_id=jid,
            metrics=JourneyMetrics(
                time_min_p50=time_p50,
                time_min_p90=time_p50 + 8,
                p_on_time=p_ot,
                total_cost_inr=cost,
                cost_is_estimate=False,
                crowd_level="Medium",
                crowd_score=crowd,
                seat_chance=0.5,
                safety_score=safety,
                walk_m=walk,
            ),
            model_versions={"fare": "fare-v1-rto-stub"},
        )

    def make_j(jid: str, route: str = "PUN:125") -> Journey:
        return Journey(
            journey_id=jid,
            city="pune",
            legs=[
                Leg(
                    leg_id="l1",
                    mode="bus",
                    route_id=route,
                    **{"from": {"stop_id": "PUN:S_2231"}},
                    to={"stop_id": "PUN:S_3302"},
                    depart="2026-11-10T08:00:00+05:30",
                    arrive="2026-11-10T08:40:00+05:30",
                    distance_m=15000,
                )
            ],
            scheduled_total_min=40,
        )

    j_best = make_sj("j_best", time_p50=42, cost=30, walk=300, p_ot=0.88, crowd=0.4, safety=0.82)
    j_dom = make_sj("j_dom", time_p50=50, cost=35, walk=400, p_ot=0.80, crowd=0.5, safety=0.75)  # dominated by j_best
    j_fast = make_sj("j_fast", time_p50=34, cost=60, walk=250, p_ot=0.92, crowd=0.3, safety=0.85)  # trade-off (faster, pricier)
    j_over_budget = make_sj("j_budget", time_p50=25, cost=180, walk=50, p_ot=0.95)
    j_low_prob = make_sj("j_prob", time_p50=55, cost=25, walk=300, p_ot=0.45)

    scored_list = [j_best, j_dom, j_fast, j_over_budget, j_low_prob]
    journeys = [make_j(sj.journey_id) for sj in scored_list]
    weights = Weights(time=0.20, cost=0.25, safety=0.10, crowd=0.15, walk=0.20, on_time=0.10)
    constraints = Constraints(
        max_cost_inr=100,
        arrive_by="2026-11-10T09:00:00+05:30",
        max_walk_m=500,
        min_p_on_time=0.7,
    )

    # Verify exact weighted score formula directly on [j_best, j_fast]
    direct_scores = {
        sj.journey_id: sc for sj, sc in decision.compute_weighted_scores([j_best, j_fast], weights)
    }
    # For [j_best(42,30,300), j_fast(34,60,250)]:
    # j_best: time_norm=1, cost_norm=0, walk_norm=1 -> 0.20*0 + 0.25*1 + 0.10*0.82 + 0.15*0.6 + 0.20*0 + 0.10*0.88 = 0.510
    assert abs(direct_scores["j_best"] - 0.51) < 1e-4

    for lang in ("en", "hi", "mr"):
        out = decision.run(
            DecisionInput(
                scored_journeys=scored_list,
                journeys=journeys,
                constraints=constraints,
                weights=weights,
                language=lang,  # type: ignore[arg-type]
            )
        )
        removed_map = {r.journey_id: r.reason for r in out.removed}
        assert removed_map["j_budget"] == "over_budget"
        assert removed_map["j_prob"] == "low_on_time_prob"
        assert removed_map["j_dom"] == "pareto_dominated"
        assert [r.journey_id for r in out.ranked] == ["j_fast", "j_best"]
        assert decision.verify_explanation_numbers(out.explanation_text, out.facts_numbers)

    # Closest-option fallback when zero journeys pass hard budget filter
    impossible = decision.run(
        DecisionInput(
            scored_journeys=[j_over_budget],
            journeys=[make_j("j_budget", "PUN:CAB")],
            constraints=Constraints(max_cost_inr=100),
            weights=weights,
            language="en",
        )
    )
    assert len(impossible.ranked) == 1
    assert "over your Rs 100 limit" in impossible.explanation_text
    assert decision.verify_explanation_numbers(impossible.explanation_text, impossible.facts_numbers)


# ---------------------------------------------------------------------------
# Stage 4: LangGraph Orchestrator, Demo Booking, Feedback, Monitoring & API
# ---------------------------------------------------------------------------


def test_orchestrator_full_workflow_and_clarification() -> None:
    # 1. Complete end-to-end workflow for Document 2 demo query
    resp = orchestrator.run(
        PlanRequest(
            request_id="r_8f21",
            user_id="u_102",
            input_type="text",
            text="I have Rs 100, need to reach college by 9 AM, and don't want to walk much",
            language_hint="en",
            user_location=Coords(lat=18.5913, lon=73.7389),
            now="2026-11-10T07:40:00+05:30",
        )
    )
    assert resp.status == "ok"
    assert resp.language == "en"
    assert len(resp.recommendations) >= 1
    assert resp.recommendations[0].rank == 1
    assert resp.recommendations[0].metrics.total_cost_inr <= 100.0
    assert resp.recommendations[0].metrics.walk_m <= 500
    assert any(r.reason == "over_budget" for r in resp.removed)
    assert resp.next_bus_advice is not None
    assert len(resp.what_if) == 4
    assert "routes_are_simulated" in resp.warnings
    assert resp.model_versions
    assert resp.explanation_text

    # 2. Clarification stops workflow before routing
    clar_resp = orchestrator.run(
        PlanRequest(
            request_id="r_clar",
            user_id="u_102",
            input_type="text",
            text="I have Rs 100",
            user_location=Coords(lat=18.5913, lon=73.7389),
            now="2026-11-10T07:40:00+05:30",
        )
    )
    assert clar_resp.status == "clarify"
    assert clar_resp.clarification_question is not None
    assert clar_resp.recommendations == []


def test_orchestrator_error_handling_and_warning_preservation(monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. Model endpoint failure warning preserved end-to-end
    def failing_model(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"detail": "down"})

    failing_client = ModelClient(
        use_stub_overrides={"crowd": False},
        http_client=httpx.Client(transport=httpx.MockTransport(failing_model)),
    )
    resp = orchestrator.run(
        PlanRequest(
            request_id="r_warn",
            text="Hinjewadi Phase 1 to COEP under Rs 100",
            now="2026-11-10T07:40:00+05:30",
        ),
        model_client=failing_client,
    )
    assert resp.status == "ok"
    assert "crowd_endpoint_fallback_stub" in resp.warnings
    assert "routes_are_simulated" in resp.warnings
    assert len(resp.recommendations) >= 1

    # 2. Next-Bus agent crash is isolated and recommendations still return
    def boom_next_bus(*_args, **_kwargs):
        raise RuntimeError("next_bus crash")

    monkeypatch.setattr(next_bus, "run_with_warnings", boom_next_bus)
    resp_nb_err = orchestrator.run(
        PlanRequest(
            request_id="r_nb_err",
            text="Hinjewadi Phase 1 to COEP under Rs 100",
            now="2026-11-10T07:40:00+05:30",
        )
    )
    assert resp_nb_err.status == "ok"
    assert "next_bus_failed_fallback" in resp_nb_err.warnings
    assert resp_nb_err.next_bus_advice is None
    assert len(resp_nb_err.recommendations) >= 1

    # 3. Route planner crash produces safe meaningful empty response
    def boom_routes(*_args, **_kwargs):
        raise RuntimeError("routing engine down")

    monkeypatch.setattr(route_planner, "run", boom_routes)
    resp_rp_err = orchestrator.run(
        PlanRequest(
            request_id="r_rp_err",
            text="Hinjewadi Phase 1 to COEP",
            now="2026-11-10T07:40:00+05:30",
        )
    )
    assert resp_rp_err.status == "ok"
    assert "route_planner_failed_fallback" in resp_rp_err.warnings
    assert resp_rp_err.recommendations == []
    assert "No routes" in resp_rp_err.explanation_text


def test_fastapi_health_plan_book_feedback_and_monitor() -> None:
    app = create_app()
    client = TestClient(app)

    # 1. GET /health
    health_res = client.get("/health")
    assert health_res.status_code == 200
    health_data = health_res.json()
    assert health_data["status"] == "ok"
    assert health_data["mode"] == "simulated_mvp"

    # 2. POST /v1/plan (English & Marathi)
    plan_res = client.post(
        "/v1/plan",
        json={
            "request_id": "r_api_1",
            "user_id": "u_102",
            "input_type": "text",
            "text": "I have Rs 100, need to reach college by 9 AM, and don't want to walk much",
            "language_hint": "en",
            "user_location": {"lat": 18.5913, "lon": 73.7389},
            "now": "2026-11-10T07:40:00+05:30",
        },
    )
    assert plan_res.status_code == 200
    plan_data = plan_res.json()
    assert plan_data["status"] == "ok"
    assert len(plan_data["recommendations"]) >= 1
    top_rec = plan_data["recommendations"][0]
    chosen_journey_id = top_rec["journey"]["journey_id"]
    unit_cost = top_rec["metrics"]["total_cost_inr"]

    mr_plan = client.post(
        "/v1/plan",
        json={
            "request_id": "r_api_mr",
            "user_id": "u_103",
            "input_type": "text",
            "text": "मला शिवाजीनगर ते दगडूशेठ जवळ जायचे आहे",
            "language_hint": "mr",
            "now": "2026-11-10T07:40:00+05:30",
        },
    )
    assert mr_plan.status_code == 200
    assert mr_plan.json()["language"] == "mr"

    # 3. POST /v1/book (valid demo booking + QR + is_demo + total_cost_inr)
    book_res = client.post(
        "/v1/book",
        json={
            "user_id": "u_102",
            "journey_id": chosen_journey_id,
            "passengers": 2,
            "payment_mode": "demo",
        },
    )
    assert book_res.status_code == 200
    book_data = book_res.json()
    assert book_data["status"] == "confirmed"
    assert book_data["is_demo"] is True
    assert book_data["booking_id"].startswith("b_")
    assert "DEMO|TKT|" in book_data["ticket"]["qr_payload"]
    assert chosen_journey_id in book_data["ticket"]["qr_payload"]
    assert book_data["total_cost_inr"] == round(unit_cost * 2, 2)

    # 4. POST /v1/book rejects invalid journey_id and invalid passenger count
    bad_journey_res = client.post(
        "/v1/book",
        json={
            "user_id": "u_102",
            "journey_id": "j_does_not_exist",
            "passengers": 1,
            "payment_mode": "demo",
        },
    )
    assert bad_journey_res.status_code == 404

    bad_pax_res = client.post(
        "/v1/book",
        json={
            "user_id": "u_102",
            "journey_id": chosen_journey_id,
            "passengers": 0,
            "payment_mode": "demo",
        },
    )
    assert bad_pax_res.status_code == 422

    # 5. POST /v1/feedback (validation + anonymized storage)
    fb_res = client.post(
        "/v1/feedback",
        json={
            "route_id": "PUN:125",
            "stop_id": "PUN:S_2231",
            "time": "2026-11-10T08:10:00+05:30",
            "crowd": "Standing",
            "could_board": True,
        },
    )
    assert fb_res.status_code == 200
    assert fb_res.json()["feedback_saved"] is True
    saved_rows = app.state.feedback_service.get_feedback_records()
    assert len(saved_rows) == 1
    assert set(saved_rows[0].keys()) == {"route_id", "stop_id", "time", "crowd", "could_board"}

    bad_fb_res = client.post(
        "/v1/feedback",
        json={
            "route_id": "PUN:125",
            "stop_id": "PUN:S_2231",
            "time": "2026-11-10T08:10:00+05:30",
            "crowd": "InvalidCrowdValue",
            "could_board": True,
        },
    )
    assert bad_fb_res.status_code == 422

    # 6. POST /v1/monitor (simulated live delay + cancellation events)
    mon_res = client.post(
        "/v1/monitor",
        json={
            "booking_id": book_data["booking_id"],
            "live_events": [
                {"type": "delay", "route_id": "PUN:125", "delay_min": 12},
                {"type": "cancellation", "route_id": "PUN:114"},
            ],
        },
    )
    assert mon_res.status_code == 200
    mon_data = mon_res.json()
    assert len(mon_data["alerts"]) == 2
    assert mon_data["alerts"][0]["suggested_action"] == "rebook"
    assert "[SIMULATED]" in mon_data["alerts"][0]["message"]
    assert mon_data["alerts"][1]["type"] == "cancellation"


# ---------------------------------------------------------------------------
# Agent 2 Gap Fixes: Geocoding, ASR, LLM Adapter, User Defaults & Edge Cases
# ---------------------------------------------------------------------------


def test_agent2_unknown_origin_and_hindi_marathi_single_origins() -> None:
    # 1. Explicit unknown origin must NOT silently fall back to user_location
    res = conversation.run(
        ConversationInput(
            request_id="r_unk_o",
            text="from Baner to COEP",
            user_location=Coords(lat=18.5913, lon=73.7389),
            now="2026-11-10T07:40:00+05:30",
        )
    )
    assert res.needs_clarification is True
    assert res.origin is None
    assert "starting" in (res.clarification_question or "").lower()

    # 2. Hindi 'से' single origin without destination
    hi_single = conversation.run(
        ConversationInput(
            request_id="r_hi_o",
            text="अंधेरी से",
            language_hint="hi",
            now="2026-11-10T08:00:00+05:30",
        )
    )
    assert hi_single.needs_clarification is True
    assert hi_single.origin is not None and hi_single.origin.name == "Andheri"
    assert hi_single.destination is None

    # 3. Marathi 'पासून' single origin without destination
    mr_single = conversation.run(
        ConversationInput(
            request_id="r_mr_o",
            text="शिवाजीनगर पासून",
            language_hint="mr",
            now="2026-11-10T08:00:00+05:30",
        )
    )
    assert mr_single.needs_clarification is True
    assert mr_single.origin is not None and mr_single.origin.name == "Shivajinagar"
    assert mr_single.destination is None


def test_agent2_devanagari_mode_filters_and_ambiguous_walk() -> None:
    hi_metro = conversation.run(
        ConversationInput(
            request_id="r_hi_m",
            text="अंधेरी से घाटकोपर सिर्फ मेट्रो से जाना है",
            language_hint="hi",
            now="2026-11-10T08:00:00+05:30",
        )
    )
    assert hi_metro.needs_clarification is False
    assert hi_metro.constraints.modes_allowed == ["metro"]

    mr_bus = conversation.run(
        ConversationInput(
            request_id="r_mr_b",
            text="शिवाजीनगर ते स्वारगेट फक्त बस पाहिजे",
            language_hint="mr",
            now="2026-11-10T08:00:00+05:30",
        )
    )
    assert mr_bus.needs_clarification is False
    assert mr_bus.constraints.modes_allowed == ["bus"]

    no_cab = conversation.run(
        ConversationInput(
            request_id="r_mr_nocab",
            text="पुणे स्टेशन ते हिंजवडी कॅब नको",
            language_hint="mr",
            now="2026-11-10T08:00:00+05:30",
        )
    )
    assert no_cab.needs_clarification is False
    assert "cab" not in no_cab.constraints.modes_allowed

    # Ambiguous walking preference asks one short clarification question
    ambig_walk = conversation.run(
        ConversationInput(
            request_id="r_amb_w",
            text="Hinjewadi Phase 1 to COEP, maybe walk?",
            now="2026-11-10T08:00:00+05:30",
        )
    )
    assert ambig_walk.needs_clarification is True
    assert "walking" in (ambig_walk.clarification_question or "").lower()


def test_geocoding_stops_fuzzy_matching_and_ambiguity() -> None:
    # Stop lookup across STOPS
    stop_res = geocode_place("Vanaz Metro Station", city_hint="pune")
    assert stop_res.status == "resolved"
    assert stop_res.is_simulated is True
    assert stop_res.place is not None and stop_res.place.stop_id == "PUN:S_M01"

    # Fuzzy matching for minor typos
    fuzzy_pune = geocode_place("Hinjewdi", city_hint="pune")
    assert fuzzy_pune.status == "resolved"
    assert fuzzy_pune.place is not None
    assert fuzzy_pune.place.name == "Hinjewadi Phase 1"
    assert fuzzy_pune.place.match_type == "fuzzy"

    fuzzy_mum = geocode_place("Andhri", city_hint="mumbai")
    assert fuzzy_mum.status == "resolved"
    assert fuzzy_mum.place is not None and fuzzy_mum.place.name == "Andheri"

    fuzzy_nsk = geocode_place("Panchvati", city_hint="nashik")
    assert fuzzy_nsk.status == "resolved"
    assert fuzzy_nsk.place is not None and fuzzy_nsk.place.name == "Panchavati"

    # Ambiguous generic query never silently picks one place
    amb = geocode_place("station", city_hint="pune")
    assert amb.status == "ambiguous"
    assert len(amb.candidates) >= 2

    amb_conv = conversation.run(
        ConversationInput(
            request_id="r_amb_p",
            text="from station to COEP",
            now="2026-11-10T08:00:00+05:30",
        )
    )
    assert amb_conv.needs_clarification is True
    assert "station" in (amb_conv.clarification_question or "").lower()


def test_user_defaults_forwarded_through_orchestrator() -> None:
    custom_weights = Weights(time=0.10, cost=0.10, safety=0.50, crowd=0.10, walk=0.10, on_time=0.10)
    resp = orchestrator.run(
        PlanRequest(
            request_id="r_udef",
            text="Hinjewadi Phase 1 to COEP",
            now="2026-11-10T07:40:00+05:30",
            user_defaults=UserDefaults(weights=custom_weights, max_walk_m=300),
        )
    )
    assert resp.status == "ok"
    assert len(resp.recommendations) >= 1
    # Because max_walk_m=300 was forwarded, auto last-mile or <=300m walk routes pass
    assert all(rec.metrics.walk_m <= 350 for rec in resp.recommendations)


def test_voice_asr_stub_and_endpoint_fallback() -> None:
    # 1. Default offline stub does not pretend transcription succeeded
    parsed_offline, warns_offline = conversation.run_with_warnings(
        ConversationInput(
            request_id="r_v1",
            input_type="voice",
            audio_url="https://example.com/audio.wav",
            language_hint="mr",
            now="2026-11-10T07:40:00+05:30",
        )
    )
    assert parsed_offline.needs_clarification is True
    assert "asr_not_configured_fallback" in warns_offline

    # 2. Configured ASR endpoint success transcribes and parses query
    def ok_asr(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/asr"
        return httpx.Response(
            200,
            json={"text": "Hinjewadi Phase 1 to COEP under Rs 90", "language": "en"},
        )

    asr_ok = ASRClient(
        asr_url="http://asr.local/asr",
        use_stub=False,
        http_client=httpx.Client(transport=httpx.MockTransport(ok_asr)),
    )
    parsed_voice, warns_voice = conversation.run_with_warnings(
        ConversationInput(
            request_id="r_v2",
            input_type="voice",
            audio_url="https://example.com/audio.wav",
            now="2026-11-10T07:40:00+05:30",
        ),
        asr_client=asr_ok,
    )
    assert parsed_voice.needs_clarification is False
    assert parsed_voice.origin is not None and parsed_voice.origin.name == "Hinjewadi Phase 1"
    assert parsed_voice.destination is not None and parsed_voice.destination.name == "COEP"
    assert parsed_voice.constraints.max_cost_inr == 90.0
    assert "asr_not_configured_fallback" not in warns_voice

    # 3. Configured ASR failure falls back safely with warning
    def fail_asr(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"detail": "asr down"})

    asr_fail = ASRClient(
        asr_url="http://asr.local/asr",
        use_stub=False,
        http_client=httpx.Client(transport=httpx.MockTransport(fail_asr)),
    )
    parsed_fail, warns_fail = conversation.run_with_warnings(
        ConversationInput(
            request_id="r_v3",
            input_type="voice",
            audio_url="https://example.com/audio.wav",
            now="2026-11-10T07:40:00+05:30",
        ),
        asr_client=asr_fail,
    )
    assert parsed_fail.needs_clarification is True
    assert "asr_endpoint_failed_fallback" in warns_fail


def test_llm_parser_success_invalid_schema_and_failure_fallback() -> None:
    # 1. Valid mocked LLM structured output
    def ok_llm(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": (
                                '{"language": "en", "origin_text": "Hinjewadi Phase 1", '
                                '"destination_text": "COEP", "arrive_by_text": "09:00", '
                                '"max_cost_inr": 85, "max_walk_m": 450, '
                                '"modes_allowed": ["bus", "metro"], "preferences": {"safety": 0.4}, '
                                '"walking_ambiguous": false, "confidence": 0.95}'
                            )
                        }
                    }
                ]
            },
        )

    llm_ok = LLMParseClient(
        api_key="test-key",
        http_client=httpx.Client(transport=httpx.MockTransport(ok_llm)),
    )
    parsed_ok, warns_ok = conversation.run_with_warnings(
        ConversationInput(
            request_id="r_llm_ok",
            text="Hinjewadi Phase 1 to COEP",
            now="2026-11-10T07:40:00+05:30",
        ),
        llm_client=llm_ok,
    )
    assert parsed_ok.needs_clarification is False
    assert parsed_ok.constraints.max_cost_inr == 85.0
    assert parsed_ok.constraints.max_walk_m == 450
    assert parsed_ok.constraints.modes_allowed == ["bus", "metro"]
    assert parsed_ok.constraints.arrive_by is not None and parsed_ok.constraints.arrive_by.hour == 9
    assert "llm_parse_fallback_deterministic" not in warns_ok

    # 2. Invalid schema from LLM falls back to deterministic parser with warning
    def bad_schema_llm(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"max_cost_inr": -999, "confidence": 5.0}'}}]},
        )

    llm_bad = LLMParseClient(
        api_key="test-key",
        http_client=httpx.Client(transport=httpx.MockTransport(bad_schema_llm)),
    )
    parsed_bad, warns_bad = conversation.run_with_warnings(
        ConversationInput(
            request_id="r_llm_bad",
            text="Hinjewadi Phase 1 to COEP under Rs 95",
            now="2026-11-10T07:40:00+05:30",
        ),
        llm_client=llm_bad,
    )
    assert "llm_parse_fallback_deterministic" in warns_bad
    assert parsed_bad.needs_clarification is False
    assert parsed_bad.constraints.max_cost_inr == 95.0

    # 3. LLM HTTP failure falls back to deterministic parser with warning
    def error_llm(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "llm unavailable"})

    llm_err = LLMParseClient(
        api_key="test-key",
        http_client=httpx.Client(transport=httpx.MockTransport(error_llm)),
    )
    parsed_err, warns_err = conversation.run_with_warnings(
        ConversationInput(
            request_id="r_llm_err",
            text="Andheri to Dadar under Rs 75",
            now="2026-11-10T08:00:00+05:30",
        ),
        llm_client=llm_err,
    )
    assert "llm_parse_fallback_deterministic" in warns_err
    assert parsed_err.needs_clarification is False
    assert parsed_err.origin is not None and parsed_err.origin.name == "Andheri"
    assert parsed_err.destination is not None and parsed_err.destination.name == "Dadar"
    assert parsed_err.constraints.max_cost_inr == 75.0


# ---------------------------------------------------------------------------
# Agent 3 Improvements: Modes, Validation, Departures, Constraints & Provider
# ---------------------------------------------------------------------------


def test_agent3_modes_direct_and_mixed_leg_connectivity() -> None:
    # 1. Direct bus (Pune)
    bus_out = route_planner.run(
        RoutePlannerInput(
            origin=Coords(lat=18.5913, lon=73.7389),
            destination=Coords(lat=18.5293, lon=73.8568),
            depart_after="2026-11-10T07:40:00+05:30",
            modes_allowed=["bus"],
        )
    )
    assert bus_out.status == "ok"
    assert bus_out.is_simulated is True
    assert any(
        j.transfers == 0 and any(leg.mode == "bus" for leg in j.legs)
        for j in bus_out.candidates
    )

    # 2. Direct metro (Pune & Mumbai) & Direct train (Mumbai)
    metro_out = route_planner.run(
        RoutePlannerInput(
            origin=Coords(lat=18.5112, lon=73.8054),
            destination=Coords(lat=18.5308, lon=73.8475),
            depart_after="2026-11-10T08:00:00+05:30",
            modes_allowed=["metro"],
        )
    )
    assert metro_out.status == "ok"
    assert all(
        leg.mode in ("walk", "metro") for j in metro_out.candidates for leg in j.legs
    )

    train_out = route_planner.run(
        RoutePlannerInput(
            origin=Coords(lat=19.1197, lon=72.8464),
            destination=Coords(lat=19.0178, lon=72.8478),
            depart_after="2026-11-10T08:00:00+05:30",
            modes_allowed=["train"],
        )
    )
    assert train_out.status == "ok"
    assert any(leg.mode == "train" for j in train_out.candidates for leg in j.legs)

    # 3. Walking-only route
    walk_out = route_planner.run(
        RoutePlannerInput(
            origin=Coords(lat=18.5308, lon=73.8475),
            destination=Coords(lat=18.5293, lon=73.8568),
            depart_after="2026-11-10T08:00:00+05:30",
            modes_allowed=["walk"],
        )
    )
    assert walk_out.status == "ok"
    assert len(walk_out.candidates) == 1
    assert walk_out.candidates[0].legs[0].mode == "walk"

    # 4. Auto and cab routes
    road_out = route_planner.run(
        RoutePlannerInput(
            origin=Coords(lat=19.9975, lon=73.7898),
            destination=Coords(lat=19.9537, lon=73.8396),
            depart_after="2026-11-10T08:00:00+05:30",
            modes_allowed=["auto", "cab"],
        )
    )
    modes_seen = {leg.mode for j in road_out.candidates for leg in j.legs}
    assert modes_seen == {"auto", "cab"}

    # 5. Mixed route with 1 transfer & strict leg connectivity check
    mixed_out = route_planner.run(
        RoutePlannerInput(
            origin=Coords(lat=19.1197, lon=72.8464),
            destination=Coords(lat=18.9398, lon=72.8355),
            depart_after="2026-11-10T08:00:00+05:30",
            modes_allowed=["train", "bus"],
        )
    )
    mixed = [j for j in mixed_out.candidates if j.transfers == 1]
    assert len(mixed) >= 1
    for mj in mixed:
        assert route_planner.validate_journey(mj) == []
        for idx in range(1, len(mj.legs)):
            assert mj.legs[idx].depart >= mj.legs[idx - 1].arrive
            assert mj.legs[idx - 1].to_loc.stop_id == mj.legs[idx].from_loc.stop_id


def test_agent3_departures_and_constraints() -> None:
    req_time = datetime.fromisoformat("2026-11-10T07:40:00+05:30")
    out = route_planner.run(
        RoutePlannerInput(
            origin=Coords(lat=18.5913, lon=73.7389),
            destination=Coords(lat=18.5293, lon=73.8568),
            depart_after=req_time,
        )
    )
    pun125 = [j for j in out.candidates if any(leg.route_id == "PUN:125" for leg in j.legs)]
    assert len(pun125) == 3
    for j in pun125:
        transit_leg = next(leg for leg in j.legs if leg.route_id == "PUN:125")
        assert transit_leg.depart >= req_time
        assert j.is_simulated is True

    # Maximum walking distance constraint filters out long walks
    tight_walk = route_planner.run(
        RoutePlannerInput(
            origin=Coords(lat=18.5913, lon=73.7389),
            destination=Coords(lat=18.5293, lon=73.8568),
            depart_after=req_time,
            max_walk_m=550,
        )
    )
    assert tight_walk.status == "ok"
    for j in tight_walk.candidates:
        walk_m = sum(leg.distance_m for leg in j.legs if leg.mode == "walk")
        assert walk_m <= 550

    # Budget and deadline constraints enforced cleanly
    tight_budget = route_planner.run(
        RoutePlannerInput(
            origin=Coords(lat=18.5913, lon=73.7389),
            destination=Coords(lat=18.5293, lon=73.8568),
            depart_after=req_time,
            max_cost_inr=30.0,
            modes_allowed=["bus", "cab"],
        )
    )
    assert all(
        leg.mode != "cab" for j in tight_budget.candidates for leg in j.legs
    )

    impossible_deadline = route_planner.run(
        RoutePlannerInput(
            origin=Coords(lat=18.5913, lon=73.7389),
            destination=Coords(lat=18.5293, lon=73.8568),
            depart_after=req_time,
            arrive_by="2026-11-10T07:42:00+05:30",
        )
    )
    assert impossible_deadline.status == "unavailable"
    assert impossible_deadline.candidates == []

    # Off-hours simulated schedule returns insufficient schedule data warning
    night_out = route_planner.run(
        RoutePlannerInput(
            origin=Coords(lat=18.5913, lon=73.7389),
            destination=Coords(lat=18.5293, lon=73.8568),
            depart_after="2026-11-10T02:00:00+05:30",
            modes_allowed=["bus"],
        )
    )
    assert night_out.status == "unavailable"
    assert "insufficient_schedule_data_for_time" in night_out.warnings


def test_agent3_validation_dedupe_and_provider_fallback() -> None:
    # 1. Missing or out-of-bounds origin/destination
    missing = route_planner.run(
        RoutePlannerInput(
            origin=None,
            destination=Coords(lat=18.5293, lon=73.8568),
            depart_after="2026-11-10T08:00:00+05:30",
        )
    )
    assert missing.status == "unavailable"
    assert "missing_origin_or_destination" in missing.warnings

    outside = route_planner.run(
        RoutePlannerInput(
            origin=Coords(lat=28.6139, lon=77.2090),  # New Delhi
            destination=Coords(lat=18.5293, lon=73.8568),
            depart_after="2026-11-10T08:00:00+05:30",
        )
    )
    assert outside.status == "unavailable"
    assert "location_outside_supported_cities" in outside.warnings

    # 2. Same origin and destination rejected cleanly
    same_pts = route_planner.run(
        RoutePlannerInput(
            origin=Coords(lat=18.5293, lon=73.8568),
            destination=Coords(lat=18.5293, lon=73.8568),
            depart_after="2026-11-10T08:00:00+05:30",
        )
    )
    assert same_pts.status == "unavailable"
    assert "same_origin_and_destination" in same_pts.warnings

    # 3. Disconnected transfer & invalid journey data rejected by validate_journey
    disconnected = Journey(
        journey_id="j_bad_transfer",
        city="pune",
        legs=[
            Leg(
                leg_id="l1",
                mode="bus",
                route_id="PUN:125",
                trip_id="PUN:125_0800_01",
                **{"from": LocationPoint(stop_id="PUN:S_2231")},
                to=LocationPoint(stop_id="PUN:S_3302"),
                depart="2026-11-10T08:00:00+05:30",
                arrive="2026-11-10T08:20:00+05:30",
                distance_m=5000,
            ),
            Leg(
                leg_id="l2",
                mode="metro",
                route_id="PUN:METRO_AQUA",
                trip_id="PUN:METRO_0825_01",
                **{"from": LocationPoint(stop_id="PUN:S_M01")},  # disconnected from PUN:S_3302!
                to=LocationPoint(stop_id="PUN:S_3301"),
                depart="2026-11-10T08:25:00+05:30",
                arrive="2026-11-10T08:39:00+05:30",
                distance_m=5800,
            ),
        ],
        transfers=1,
        scheduled_total_min=39,
    )
    errs = route_planner.validate_journey(disconnected)
    assert any(e.startswith("disconnected_transfer") for e in errs)

    unknown_stop_j = disconnected.model_copy(deep=True)
    unknown_stop_j.legs[0].to_loc = LocationPoint(stop_id="PUN:UNKNOWN_STOP")
    unknown_errs = route_planner.validate_journey(unknown_stop_j)
    assert any(e.startswith("unknown_to_stop") for e in unknown_errs)

    # 4. Deduplication ignores journey_id and display name differences
    j_a = Journey(
        journey_id="j_a",
        city="pune",
        legs=[
            Leg(
                leg_id="l1",
                mode="bus",
                route_id="PUN:125",
                trip_id="PUN:125_0800_01",
                **{"from": LocationPoint(name="Stop A", stop_id="PUN:S_2231")},
                to=LocationPoint(name="Stop B", stop_id="PUN:S_3302"),
                depart="2026-11-10T08:00:00+05:30",
                arrive="2026-11-10T08:38:00+05:30",
                distance_m=15200,
            )
        ],
        scheduled_total_min=38,
    )
    j_b = j_a.model_copy(deep=True)
    j_b.journey_id = "j_b"
    j_b.legs[0].from_loc.name = "Different Display Name"
    assert len(route_planner.dedupe_journeys([j_a, j_b])) == 1

    # 5. Routing provider fallback when external OTP service is unavailable
    def failing_otp(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"detail": "otp unavailable"})

    provider = OTPRoutingProvider(
        otp_url="http://otp.local:8080",
        use_stub=False,
        http_client=httpx.Client(transport=httpx.MockTransport(failing_otp)),
    )
    fb_out = route_planner.run(
        RoutePlannerInput(
            origin=Coords(lat=18.5913, lon=73.7389),
            destination=Coords(lat=18.5293, lon=73.8568),
            depart_after="2026-11-10T07:40:00+05:30",
        ),
        provider=provider,
    )
    assert fb_out.status == "ok"
    assert fb_out.is_simulated is True
    assert "otp_unavailable_fallback_simulated" in fb_out.warnings
    assert len(fb_out.candidates) >= 3


# ---------------------------------------------------------------------------
# Agent 4 Improvements: First/Last-Mile, Accessibility, Constraints & OSM Mock
# ---------------------------------------------------------------------------


def test_agent4_first_last_mile_distances_time_and_no_double_counting() -> None:
    # Transit-only journey without walk legs -> Agent 4 attaches first & last mile cleanly
    transit_only = Journey(
        journey_id="j_tr_only",
        city="pune",
        legs=[
            Leg(
                leg_id="l_bus",
                mode="bus",
                route_id="PUN:125",
                trip_id="PUN:125_0810_01",
                **{"from": LocationPoint(stop_id="PUN:S_2231", name="Hinjewadi Chowk", lat=18.5905, lon=73.7412)},
                to=LocationPoint(stop_id="PUN:S_3302", name="COEP Gate", lat=18.5290, lon=73.8550),
                depart="2026-11-10T08:10:00+05:30",
                arrive="2026-11-10T08:48:00+05:30",
                distance_m=15200,
            )
        ],
        transfers=0,
        scheduled_total_min=38,
    )
    enriched, warns = last_mile.run_with_warnings(
        LastMileInput(
            candidates=[transit_only],
            time="2026-11-10T07:55:00+05:30",
            max_walk_m=1000,
            origin=Coords(lat=18.5913, lon=73.7389),
            destination=Coords(lat=18.5293, lon=73.8568),
        )
    )
    assert warns == []
    j = enriched[0]
    assert len(j.legs) == 3
    assert j.legs[0].mode == "walk" and j.legs[2].mode == "walk"
    assert j.first_mile is not None and j.last_mile is not None
    assert j.first_mile.distance_m == j.legs[0].distance_m
    assert j.last_mile.distance_m == j.legs[2].distance_m
    assert j.first_mile.duration_min > 0 and j.last_mile.duration_min > 0
    assert j.model_versions.get("lastmile") == "lastmile-v0.1.0-stub"
    # Total walk distance equals sum of walk legs (no double counting)
    scored = scoring.run(
        ScoringInput(
            journeys=[j],
            constraints=Constraints(),
            now="2026-11-10T07:55:00+05:30",
        )
    )
    assert scored[0].metrics.walk_m == j.first_mile.distance_m + j.last_mile.distance_m
    assert "lastmile" in scored[0].model_versions


def test_agent4_auto_exclusion_walk_only_and_dedupe() -> None:
    pune_out = route_planner.run(
        RoutePlannerInput(
            origin=Coords(lat=18.5913, lon=73.7389),
            destination=Coords(lat=18.5164, lon=73.8561),
            depart_after="2026-11-10T07:40:00+05:30",
        )
    )
    # 1. Auto excluded -> no _auto variants generated
    no_auto = last_mile.run(
        LastMileInput(
            candidates=pune_out.candidates,
            time="2026-11-10T07:40:00+05:30",
            max_walk_m=500,
            modes_allowed=["bus", "metro"],
        )
    )
    assert not any(j.journey_id.endswith("_auto") for j in no_auto)

    # 2. Walk-only preference -> no _auto variants generated
    walk_only = last_mile.run(
        LastMileInput(
            candidates=pune_out.candidates,
            time="2026-11-10T07:40:00+05:30",
            max_walk_m=500,
            modes_allowed=["walk"],
        )
    )
    assert not any(j.journey_id.endswith("_auto") for j in walk_only)

    # 3. Duplicate candidates removed cleanly
    dup = pune_out.candidates[0].model_copy(deep=True)
    dup.journey_id = "j_dup_lm"
    deduped = last_mile.run(
        LastMileInput(
            candidates=[pune_out.candidates[0], dup],
            time="2026-11-10T07:40:00+05:30",
            max_walk_m=500,
        )
    )
    assert len([j for j in deduped if not j.journey_id.endswith("_auto")]) == 1


def test_agent4_accessibility_statuses_and_missing_coordinates() -> None:
    # 1. Accessible vs Inaccessible vs Unknown stops
    j_inaccessible = Journey(
        journey_id="j_mum_dadar",
        city="mumbai",
        legs=[
            Leg(
                leg_id="l1",
                mode="walk",
                **{"from": LocationPoint(name="Origin", lat=19.0190, lon=72.8490)},
                to=LocationPoint(stop_id="MUM:S_DAD", name="Dadar", lat=19.0178, lon=72.8478),
                depart="2026-11-10T08:00:00+05:30",
                arrive="2026-11-10T08:03:00+05:30",
                distance_m=220,
            ),
            Leg(
                leg_id="l2",
                mode="train",
                route_id="MUM:WR_FAST",
                trip_id="MUM:WR_0805_01",
                **{"from": LocationPoint(stop_id="MUM:S_DAD", lat=19.0178, lon=72.8478)},
                to=LocationPoint(stop_id="MUM:S_AND", lat=19.1197, lon=72.8464),
                depart="2026-11-10T08:05:00+05:30",
                arrive="2026-11-10T08:25:00+05:30",
                distance_m=12500,
            ),
        ],
        scheduled_total_min=25,
    )
    res_inacc, warns_inacc = last_mile.run_with_warnings(
        LastMileInput(candidates=[j_inaccessible], time="2026-11-10T08:00:00+05:30")
    )
    assert warns_inacc == []
    assert res_inacc[0].first_mile is not None and res_inacc[0].first_mile.accessibility is not None
    assert res_inacc[0].first_mile.accessibility.accessibility_status == "inaccessible"
    assert res_inacc[0].first_mile.accessibility.step_free is False
    assert res_inacc[0].first_mile.accessibility.has_stairs is True

    # 2. Unknown stop must NEVER be marked accessible
    j_unknown_stop = Journey(
        journey_id="j_unk_acc",
        city="pune",
        legs=[
            Leg(
                leg_id="l1",
                mode="walk",
                **{"from": LocationPoint(name="Origin", lat=18.5913, lon=73.7389)},
                to=LocationPoint(stop_id="PUN:UNLISTED_STOP", name="New Stop", lat=18.5900, lon=73.7400),
                depart="2026-11-10T08:00:00+05:30",
                arrive="2026-11-10T08:04:00+05:30",
                distance_m=280,
            ),
            Leg(
                leg_id="l2",
                mode="bus",
                route_id="PUN:999",
                trip_id="PUN:999_0805",
                **{"from": LocationPoint(stop_id="PUN:UNLISTED_STOP", lat=18.5900, lon=73.7400)},
                to=LocationPoint(stop_id="PUN:S_3302", lat=18.5290, lon=73.8550),
                depart="2026-11-10T08:05:00+05:30",
                arrive="2026-11-10T08:40:00+05:30",
                distance_m=14000,
            ),
        ],
        scheduled_total_min=40,
    )
    res_unk, warns_unk = last_mile.run_with_warnings(
        LastMileInput(candidates=[j_unknown_stop], time="2026-11-10T08:00:00+05:30")
    )
    assert "accessibility_info_unavailable" in warns_unk
    assert res_unk[0].first_mile is not None and res_unk[0].first_mile.accessibility is not None
    assert res_unk[0].first_mile.accessibility.accessibility_status == "unknown"
    assert res_unk[0].first_mile.accessibility.step_free is None

    # 3. Missing coordinates produces warning and does not invent coordinates
    j_no_coords = Journey(
        journey_id="j_no_coords",
        city="pune",
        legs=[
            Leg(
                leg_id="l1",
                mode="walk",
                **{"from": LocationPoint(name="Origin")},
                to=LocationPoint(stop_id="PUN:UNLISTED_STOP"),
                depart="2026-11-10T08:00:00+05:30",
                arrive="2026-11-10T08:05:00+05:30",
                distance_m=300,
            ),
            Leg(
                leg_id="l2",
                mode="bus",
                route_id="PUN:125",
                trip_id="PUN:125_0810",
                **{"from": LocationPoint(stop_id="PUN:UNLISTED_STOP")},
                to=LocationPoint(stop_id="PUN:S_3302"),
                depart="2026-11-10T08:10:00+05:30",
                arrive="2026-11-10T08:48:00+05:30",
                distance_m=15200,
            ),
        ],
        scheduled_total_min=48,
    )
    res_nc, warns_nc = last_mile.run_with_warnings(
        LastMileInput(candidates=[j_no_coords], time="2026-11-10T08:00:00+05:30")
    )
    assert "missing_last_mile_coordinates" in warns_nc
    assert len(res_nc) == 1
    assert res_nc[0].first_mile is None


def test_agent4_model_failures_invalid_responses_and_osm_provider_mock() -> None:
    pune_out = route_planner.run(
        RoutePlannerInput(
            origin=Coords(lat=18.5913, lon=73.7389),
            destination=Coords(lat=18.5164, lon=73.8561),
            depart_after="2026-11-10T07:40:00+05:30",
        )
    )

    # 1. Invalid lastmile schema response & fare timeout -> falls back to stubs without dropping journeys
    def mixed_failure_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/predict/lastmile":
            return httpx.Response(200, json={"items": [{"bad_field": "invalid"}]})
        return httpx.Response(504, json={"detail": "fare timeout"})

    failing_client = ModelClient(
        use_stub_overrides={"lastmile": False, "fare": False},
        http_client=httpx.Client(transport=httpx.MockTransport(mixed_failure_handler)),
    )
    enriched_fb, warns_fb = last_mile.run_with_warnings(
        LastMileInput(
            candidates=pune_out.candidates,
            time="2026-11-10T07:40:00+05:30",
            max_walk_m=500,
        ),
        model_client=failing_client,
    )
    assert len(enriched_fb) > len(pune_out.candidates)
    assert "lastmile_endpoint_fallback_stub" in warns_fb
    assert "fare_endpoint_fallback_stub" in warns_fb

    # 2. Mocked OSM walking provider success & failure fallback
    def ok_osm(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"distance_m": 420, "duration_min": 5.6})

    osm_ok = OSMWalkingProvider(
        osm_url="http://osm.local",
        use_stub=False,
        http_client=httpx.Client(transport=httpx.MockTransport(ok_osm)),
    )
    seg_ok = osm_ok.get_walking_segment(
        Coords(lat=18.5913, lon=73.7389),
        Coords(lat=18.5905, lon=73.7412),
    )
    assert seg_ok.distance_m == 420
    assert seg_ok.is_simulated is False
    assert seg_ok.warning is None

    def fail_osm(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"detail": "osm unavailable"})

    osm_fail = OSMWalkingProvider(
        osm_url="http://osm.local",
        use_stub=False,
        http_client=httpx.Client(transport=httpx.MockTransport(fail_osm)),
    )
    _enriched_osm, warns_osm = last_mile.run_with_warnings(
        LastMileInput(
            candidates=pune_out.candidates[:2],
            time="2026-11-10T07:40:00+05:30",
            max_walk_m=500,
        ),
        walking_provider=osm_fail,
    )
    assert "osm_provider_unavailable_fallback_simulated" in warns_osm


# ---------------------------------------------------------------------------
# Agent 5 Improvements: Batching, Alignment, Resilience & Consistency
# ---------------------------------------------------------------------------


def _sample_transit_journey(jid: str, route_id: str, trip_id: str, depart_str: str, arrive_str: str) -> Journey:
    return Journey(
        journey_id=jid,
        city="pune",
        legs=[
            Leg(
                leg_id="l_bus",
                mode="bus",
                route_id=route_id,
                trip_id=trip_id,
                **{"from": LocationPoint(stop_id="PUN:S_2231", lat=18.5905, lon=73.7412)},
                to=LocationPoint(stop_id="PUN:S_3302", lat=18.5290, lon=73.8550),
                depart=depart_str,
                arrive=arrive_str,
                distance_m=15200,
            )
        ],
        transfers=0,
        scheduled_total_min=38.0,
    )


def test_agent5_remote_batching_reordering_and_per_model_success() -> None:
    j1 = _sample_transit_journey("j_1", "PUN:125", "PUN:125_0810_01", "2026-11-10T08:10:00+05:30", "2026-11-10T08:48:00+05:30")
    j2 = _sample_transit_journey("j_2", "PUN:114", "PUN:114_0815_01", "2026-11-10T08:15:00+05:30", "2026-11-10T08:53:00+05:30")
    j_cab = Journey(
        journey_id="j_cab",
        city="pune",
        legs=[
            Leg(
                leg_id="l_cab",
                mode="cab",
                **{"from": LocationPoint(name="Origin", lat=18.5913, lon=73.7389)},
                to=LocationPoint(name="Dest", lat=18.5293, lon=73.8568),
                depart="2026-11-10T08:00:00+05:30",
                arrive="2026-11-10T08:30:00+05:30",
                distance_m=14000,
            )
        ],
        transfers=0,
        scheduled_total_min=30.0,
    )

    calls_per_model: dict[str, int] = {}

    def ok_all_models(request: httpx.Request) -> httpx.Response:
        model = request.url.path.split("/")[-1]
        calls_per_model[model] = calls_per_model.get(model, 0) + 1
        sent = json.loads(request.content)["items"]

        if model == "crowd":
            # Return REVERSED order with distinct scores to verify correlation by item_id
            items = [
                {
                    "item_id": it["item_id"],
                    "journey_id": it["journey_id"],
                    "load_pct": 25.0 if it["journey_id"] == "j_1" else 88.0,
                    "crowd_level": "Low" if it["journey_id"] == "j_1" else "High",
                    "crowd_score": 0.25 if it["journey_id"] == "j_1" else 0.88,
                    "seat_chance": 0.85 if it["journey_id"] == "j_1" else 0.12,
                    "is_estimate": False,
                    "model_version": "crowd-v2-live",
                }
                for it in reversed(sent)
            ]
            return httpx.Response(200, json={"items": items})

        if model == "delay":
            items = [
                {
                    "item_id": it["item_id"],
                    "journey_id": it["journey_id"],
                    "duration_p50_min": 41.0 if it["journey_id"] == "j_1" else 49.0,
                    "duration_p90_min": 47.0 if it["journey_id"] == "j_1" else 58.0,
                    "delay_p50_min": 3.0,
                    "delay_p90_min": 9.0,
                    "is_estimate": False,
                    "model_version": "delay-v2-live",
                }
                for it in reversed(sent)
            ]
            return httpx.Response(200, json={"items": items})

        if model == "eta":
            items = [
                {
                    "item_id": it["item_id"],
                    "journey_id": it["journey_id"],
                    "duration_p50_min": 27.0,
                    "duration_p90_min": 34.0,
                    "is_estimate": False,
                    "model_version": "eta-v2-live",
                }
                for it in sent
            ]
            return httpx.Response(200, json={"items": items})

        if model == "fare":
            items = [
                {
                    "item_id": it["item_id"],
                    "journey_id": it["journey_id"],
                    "fare_inr": 25.0 if it["mode"] == "bus" else 280.0,
                    "is_estimate": it["mode"] == "cab",
                    "model_version": "fare-v2-live",
                }
                for it in sent
            ]
            return httpx.Response(200, json={"items": items})

        # safety
        items = [
            {
                "item_id": it["item_id"],
                "journey_id": it["journey_id"],
                "safety_score": 0.91 if it["journey_id"] == "j_1" else 0.74,
                "segment_scores": [0.91],
                "stop_scores": {},
                "model_version": "safety-v2-live",
            }
            for it in reversed(sent)
        ]
        return httpx.Response(200, json={"items": items})

    client = ModelClient(
        use_stub_overrides={m: False for m in ("crowd", "delay", "eta", "fare", "safety")},
        http_client=httpx.Client(transport=httpx.MockTransport(ok_all_models)),
    )
    scored, warnings = scoring.run_with_warnings(
        ScoringInput(
            journeys=[j1, j2, j_cab],
            constraints=Constraints(arrive_by="2026-11-10T09:05:00+05:30"),
            now="2026-11-10T07:40:00+05:30",
        ),
        model_client=client,
    )
    # Exactly 1 batch call per model across all 3 journeys
    assert calls_per_model == {"crowd": 1, "delay": 1, "eta": 1, "fare": 1, "safety": 1}
    assert warnings == []

    by_id = {sj.journey_id: sj for sj in scored}
    assert by_id["j_1"].metrics.crowd_score == 0.25
    assert by_id["j_2"].metrics.crowd_score == 0.88
    assert by_id["j_1"].metrics.time_min_p50 == 41.0
    assert by_id["j_2"].metrics.time_min_p50 == 49.0
    assert by_id["j_cab"].metrics.time_min_p50 == 27.0
    assert by_id["j_1"].metrics.total_cost_inr == 25.0
    assert by_id["j_cab"].metrics.total_cost_inr == 280.0
    assert by_id["j_1"].metrics.safety_score == 0.91
    assert by_id["j_2"].metrics.safety_score == 0.74
    assert by_id["j_1"].model_versions["crowd"] == "crowd-v2-live"


def test_agent5_missing_duplicate_unexpected_and_invalid_responses() -> None:
    j1 = _sample_transit_journey("j_1", "PUN:125", "PUN:125_0810_01", "2026-11-10T08:10:00+05:30", "2026-11-10T08:48:00+05:30")
    j2 = _sample_transit_journey("j_2", "PUN:114", "PUN:114_0815_01", "2026-11-10T08:15:00+05:30", "2026-11-10T08:53:00+05:30")

    def messy_handler(request: httpx.Request) -> httpx.Response:
        model = request.url.path.split("/")[-1]
        sent = json.loads(request.content)["items"]
        if model == "crowd":
            # Include: valid j_1 twice (duplicate), unexpected item_id, mismatched journey_id for j_2 -> j_2 falls back
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "item_id": sent[0]["item_id"],
                            "journey_id": "j_1",
                            "load_pct": 30.0,
                            "crowd_level": "Low",
                            "crowd_score": 0.30,
                            "seat_chance": 0.80,
                            "is_estimate": False,
                            "model_version": "crowd-v2-live",
                        },
                        {
                            "item_id": sent[0]["item_id"],  # duplicate
                            "journey_id": "j_1",
                            "load_pct": 95.0,
                            "crowd_level": "High",
                            "crowd_score": 0.95,
                            "seat_chance": 0.05,
                            "is_estimate": False,
                            "model_version": "crowd-v2-live",
                        },
                        {
                            "item_id": "unknown:leg",  # unexpected ID
                            "journey_id": "j_999",
                            "load_pct": 50.0,
                            "crowd_level": "Medium",
                            "crowd_score": 0.50,
                            "seat_chance": 0.50,
                            "is_estimate": False,
                            "model_version": "crowd-v2-live",
                        },
                        {
                            "item_id": sent[1]["item_id"],
                            "journey_id": "j_1",  # mismatched journey_id!
                            "load_pct": 20.0,
                            "crowd_level": "Low",
                            "crowd_score": 0.20,
                            "seat_chance": 0.90,
                            "is_estimate": False,
                            "model_version": "crowd-v2-live",
                        },
                    ]
                },
            )
        # delay: invalid Pydantic item for j_1, omit j_2 -> both use stub independently
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "item_id": sent[0]["item_id"],
                        "journey_id": "j_1",
                        "duration_p50_min": -5.0,  # invalid negative duration!
                        "model_version": "bad",
                    }
                ]
            },
        )

    client = ModelClient(
        use_stub_overrides={"crowd": False, "delay": False},
        http_client=httpx.Client(transport=httpx.MockTransport(messy_handler)),
    )
    scored, warnings = scoring.run_with_warnings(
        ScoringInput(
            journeys=[j1, j2],
            constraints=Constraints(),
            now="2026-11-10T07:40:00+05:30",
        ),
        model_client=client,
    )
    assert len(scored) == 2
    by_id = {sj.journey_id: sj for sj in scored}
    # j_1 kept its first valid crowd prediction (0.30, not overwritten by duplicate 0.95)
    assert by_id["j_1"].metrics.crowd_score == 0.30
    assert by_id["j_1"].model_versions["crowd"] == "crowd-v2-live"
    # j_2 rejected mismatched journey_id and used stub
    assert by_id["j_2"].model_versions["crowd"] == "crowd-v0.1.0-stub"
    assert "crowd_duplicate_response_ignored" in warnings
    assert "crowd_unexpected_id_ignored" in warnings
    assert "crowd_mismatched_journey_id_fallback_stub" in warnings
    assert "crowd_missing_prediction_fallback_stub" in warnings
    assert "delay_invalid_output_fallback_stub" in warnings
    assert "delay_missing_prediction_fallback_stub" in warnings


def test_agent5_independent_and_simultaneous_model_failures_preserve_journeys() -> None:
    j_bus = _sample_transit_journey("j_bus", "PUN:125", "PUN:125_0810_01", "2026-11-10T08:10:00+05:30", "2026-11-10T08:48:00+05:30")
    j_cab = Journey(
        journey_id="j_cab",
        city="pune",
        legs=[
            Leg(
                leg_id="l_cab",
                mode="cab",
                **{"from": LocationPoint(name="Origin", lat=18.5913, lon=73.7389)},
                to=LocationPoint(name="Dest", lat=18.5293, lon=73.8568),
                depart="2026-11-10T08:00:00+05:30",
                arrive="2026-11-10T08:30:00+05:30",
                distance_m=14000,
            )
        ],
        transfers=0,
        scheduled_total_min=30.0,
    )

    def all_fail_handler(request: httpx.Request) -> httpx.Response:
        model = request.url.path.split("/")[-1]
        if model == "crowd":
            raise httpx.ReadTimeout("crowd timed out")
        return httpx.Response(503, json={"detail": f"{model} unavailable"})

    failing_client = ModelClient(
        use_stub_overrides={m: False for m in ("crowd", "delay", "eta", "fare", "safety")},
        http_client=httpx.Client(transport=httpx.MockTransport(all_fail_handler)),
    )
    scored, warnings = scoring.run_with_warnings(
        ScoringInput(
            journeys=[j_bus, j_cab],
            constraints=Constraints(),
            now="2026-11-10T07:40:00+05:30",
        ),
        model_client=failing_client,
    )
    assert len(scored) == 2
    for m in ("crowd", "delay", "eta", "fare", "safety"):
        assert f"{m}_endpoint_fallback_stub" in warnings

    # Partial failure: only crowd times out, safety live succeeds -> safety live version preserved
    def partial_handler(request: httpx.Request) -> httpx.Response:
        model = request.url.path.split("/")[-1]
        if model == "crowd":
            raise httpx.ReadTimeout("timeout")
        sent = json.loads(request.content)["items"]
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "item_id": it["item_id"],
                        "journey_id": it["journey_id"],
                        "safety_score": 0.87,
                        "segment_scores": [0.87],
                        "stop_scores": {},
                        "model_version": "safety-v9-live",
                    }
                    for it in sent
                ]
            },
        )

    partial_client = ModelClient(
        use_stub_overrides={"crowd": False, "safety": False},
        http_client=httpx.Client(transport=httpx.MockTransport(partial_handler)),
    )
    partial_scored, partial_warns = scoring.run_with_warnings(
        ScoringInput(journeys=[j_bus], constraints=Constraints(), now="2026-11-10T07:40:00+05:30"),
        model_client=partial_client,
    )
    assert partial_warns == ["crowd_endpoint_fallback_stub", "crowd_is_estimate"]
    assert partial_scored[0].model_versions["crowd"] == "crowd-v0.1.0-stub"
    assert partial_scored[0].model_versions["safety"] == "safety-v9-live"

    # End-to-end orchestrator warning propagation when delay model fails
    orch_resp = orchestrator.run(
        PlanRequest(
            request_id="r_orch_s5",
            text="Hinjewadi Phase 1 to COEP under Rs 100",
            now="2026-11-10T07:40:00+05:30",
        ),
        model_client=ModelClient(
            use_stub_overrides={"delay": False},
            http_client=httpx.Client(transport=httpx.MockTransport(all_fail_handler)),
        ),
    )
    assert orch_resp.status == "ok"
    assert "delay_endpoint_fallback_stub" in orch_resp.warnings
    assert len(orch_resp.recommendations) >= 1


def test_agent5_no_duplicate_fare_after_agent4_and_agent7_compatibility() -> None:
    pune_out = route_planner.run(
        RoutePlannerInput(
            origin=Coords(lat=18.5913, lon=73.7389),
            destination=Coords(lat=18.5164, lon=73.8561),
            depart_after="2026-11-10T07:40:00+05:30",
        )
    )
    enriched = last_mile.run(
        LastMileInput(
            candidates=pune_out.candidates,
            time="2026-11-10T07:40:00+05:30",
            max_walk_m=500,
        )
    )
    auto_j = next(j for j in enriched if j.journey_id.endswith("_auto") and j.last_mile and j.last_mile.mode == "auto")
    lm_auto_fare = auto_j.last_mile.cost_inr

    # Spy on fare model calls: fare must ONLY be requested for the bus leg, NOT again for Agent 4's auto leg
    fare_calls: list[dict] = []

    def spy_fare(request: httpx.Request) -> httpx.Response:
        sent = json.loads(request.content)["items"]
        fare_calls.extend(sent)
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "item_id": it["item_id"],
                        "journey_id": it["journey_id"],
                        "fare_inr": 30.0,
                        "is_estimate": False,
                        "model_version": "fare-v2-spy",
                    }
                    for it in sent
                ]
            },
        )

    scored = scoring.run(
        ScoringInput(
            journeys=[auto_j],
            constraints=Constraints(max_cost_inr=100, arrive_by="2026-11-10T09:00:00+05:30"),
            now="2026-11-10T07:40:00+05:30",
        ),
        model_client=ModelClient(
            use_stub_overrides={"fare": False},
            http_client=httpx.Client(transport=httpx.MockTransport(spy_fare)),
        ),
    )
    assert all(item["mode"] != "auto" for item in fare_calls)
    assert scored[0].metrics.total_cost_inr == 30.0 + lm_auto_fare
    assert "lastmile" in scored[0].model_versions

    # Agent 7 decision accepts Agent 5 ScoredJourney cleanly
    dec = decision.run(
        DecisionInput(
            scored_journeys=scored,
            journeys=[auto_j],
            constraints=Constraints(max_cost_inr=100),
            weights=Weights(),
        )
    )
    assert len(dec.ranked) == 1
    assert dec.ranked[0].journey_id == auto_j.journey_id


# ---------------------------------------------------------------------------
# Agent 6 Improvements: Departures, Rule Edge Cases, What-If & Live Fallback
# ---------------------------------------------------------------------------


def _make_bus_candidate(
    jid: str,
    route_id: str,
    trip_id: str,
    dep_str: str,
    arr_str: str,
    stop_id: str = "PUN:S_2231",
) -> Journey:
    return Journey(
        journey_id=jid,
        city="pune",
        legs=[
            Leg(
                leg_id="l_bus",
                mode="bus",
                route_id=route_id,
                trip_id=trip_id,
                **{"from": LocationPoint(stop_id=stop_id, lat=18.5905, lon=73.7412)},
                to=LocationPoint(stop_id="PUN:S_3302", lat=18.5290, lon=73.8550),
                depart=dep_str,
                arrive=arr_str,
                distance_m=15200,
            )
        ],
        transfers=0,
        scheduled_total_min=round(
            (datetime.fromisoformat(arr_str) - datetime.fromisoformat(dep_str)).total_seconds() / 60.0, 1
        ),
    )


def test_agent6_departures_filtering_sorting_dedupe_and_four_services() -> None:
    now = "2026-11-10T08:00:00+05:30"
    past = _make_bus_candidate("j_past", "PUN:125", "PUN:125_0750_01", "2026-11-10T07:50:00+05:30", "2026-11-10T08:28:00+05:30")
    dep3 = _make_bus_candidate("j_3", "PUN:125", "PUN:125_0820_03", "2026-11-10T08:20:00+05:30", "2026-11-10T08:58:00+05:30")
    dep1 = _make_bus_candidate("j_1", "PUN:125", "PUN:125_0805_01", "2026-11-10T08:05:00+05:30", "2026-11-10T08:43:00+05:30")
    dep1_dup = _make_bus_candidate("j_1_dup", "PUN:125", "PUN:125_0805_01_dup", "2026-11-10T08:05:00+05:30", "2026-11-10T08:43:00+05:30")
    dep2 = _make_bus_candidate("j_2", "PUN:125", "PUN:125_0812_02", "2026-11-10T08:12:00+05:30", "2026-11-10T08:50:00+05:30")
    dep4 = _make_bus_candidate("j_4", "PUN:125", "PUN:125_0830_04", "2026-11-10T08:30:00+05:30", "2026-11-10T09:08:00+05:30")

    journeys = [past, dep3, dep1, dep1_dup, dep2, dep4]
    scored = scoring.run(ScoringInput(journeys=journeys, constraints=Constraints(), now=now))

    # Spy to prove Agent 6 reuses Agent 5 crowd predictions instead of calling crowd again for scored buses
    crowd_calls: list[dict] = []

    def spy_crowd(request: httpx.Request) -> httpx.Response:
        sent = json.loads(request.content)["items"]
        crowd_calls.extend(sent)
        return httpx.Response(500)

    out, warns = next_bus.run_with_warnings(
        NextBusWhatIfInput(
            top_journeys=scored,
            journeys=journeys,
            now=now,
            constraints=Constraints(),
            weights=Weights(),
            offsets=[0],  # Leave now only -> reuses Agent 5 too!
        ),
        model_client=ModelClient(
            use_stub_overrides={"crowd": False},
            http_client=httpx.Client(transport=httpx.MockTransport(spy_crowd)),
        ),
    )
    assert crowd_calls == []  # zero redundant crowd calls!
    assert warns == []
    assert out.status == "ok"
    assert out.next_bus_advice is not None
    buses = out.next_bus_advice.buses
    assert len(buses) == 4
    assert [b.journey_id for b in buses] == ["j_1", "j_2", "j_3", "j_4"]
    assert all(b.arrives_in_min >= 5.0 for b in buses)
    assert all(b.route_id == "PUN:125" and b.stop_id == "PUN:S_2231" for b in buses)
    assert out.next_bus_advice.reason_code == "estimate_from_schedule"

    # No upcoming departures -> explicit unavailable result
    out_none, warns_none = next_bus.run_with_warnings(
        NextBusWhatIfInput(
            top_journeys=scored,
            journeys=[past],
            now=now,
            constraints=Constraints(),
            weights=Weights(),
        )
    )
    assert out_none.next_bus_advice is None
    assert "no_upcoming_transit_departures" in warns_none


def test_agent6_take_now_wait_deadlines_and_ties() -> None:
    # 1. Wait when bus2 arrives earlier (faster express) within max_extra_wait_min
    b1_slow = BusOptionAdvice(
        trip_id="T1",
        arrives_in_min=2.0,
        crowd_level="Medium",
        seat_chance=0.5,
        expected_arrival="2026-11-10T08:55:00+05:30",
    )
    b2_fast = BusOptionAdvice(
        trip_id="T2",
        arrives_in_min=6.0,
        crowd_level="Medium",
        seat_chance=0.5,
        expected_arrival="2026-11-10T08:42:00+05:30",
    )
    adv_fast = next_bus.evaluate_next_bus_rule(
        buses=[b1_slow, b2_fast],
        extra_wait_min=4.0,
        max_extra_wait_min=10,
        p_on_time_if_wait=0.9,
        min_p_on_time=0.7,
        crowd_weight=0.15,
        has_live_positions=True,
        arrive_by=datetime.fromisoformat("2026-11-10T09:00:00+05:30"),
    )
    assert adv_fast.decision == "wait"
    assert adv_fast.reason_code == "next_bus_arrives_earlier"

    # 2. Deadline constraint prevents waiting if bus2 misses arrive_by while bus1 makes it
    b1_on_time = BusOptionAdvice(
        trip_id="T1",
        arrives_in_min=2.0,
        crowd_level="High",
        seat_chance=0.1,
        expected_arrival="2026-11-10T08:56:00+05:30",
    )
    b2_late = BusOptionAdvice(
        trip_id="T2",
        arrives_in_min=9.0,
        crowd_level="Low",
        seat_chance=0.9,
        expected_arrival="2026-11-10T09:04:00+05:30",
    )
    adv_deadline = next_bus.evaluate_next_bus_rule(
        buses=[b1_on_time, b2_late],
        extra_wait_min=7.0,
        max_extra_wait_min=10,
        p_on_time_if_wait=0.5,
        min_p_on_time=0.7,
        crowd_weight=0.3,
        has_live_positions=True,
        arrive_by=datetime.fromisoformat("2026-11-10T09:00:00+05:30"),
    )
    assert adv_deadline.decision == "take_now"
    assert adv_deadline.reason_code == "take_first_bus_deadline"

    # 3. Deterministic tie resolution -> take_now
    b_tie1 = BusOptionAdvice(
        trip_id="T1",
        arrives_in_min=3.0,
        crowd_level="Medium",
        seat_chance=0.5,
        expected_arrival="2026-11-10T08:45:00+05:30",
    )
    b_tie2 = BusOptionAdvice(
        trip_id="T2",
        arrives_in_min=8.0,
        crowd_level="Medium",
        seat_chance=0.5,
        expected_arrival="2026-11-10T08:50:00+05:30",
    )
    adv_tie = next_bus.evaluate_next_bus_rule(
        buses=[b_tie1, b_tie2],
        extra_wait_min=5.0,
        max_extra_wait_min=10,
        p_on_time_if_wait=0.85,
        min_p_on_time=0.7,
        crowd_weight=0.15,
    )
    assert adv_tie.decision == "take_now"


def test_agent6_what_if_off_hours_model_fallback_and_live_provider_fallback() -> None:
    # 1. Late-night off-hours what-if scenario marks unavailable schedule slot + preserves fallback
    late_now = "2026-11-10T22:50:00+05:30"
    j_late = _make_bus_candidate("j_late", "PUN:125", "PUN:125_2255_01", "2026-11-10T22:55:00+05:30", "2026-11-10T23:33:00+05:30")
    scored_late = scoring.run(
        ScoringInput(
            journeys=[j_late],
            constraints=Constraints(arrive_by="2026-11-10T23:45:00+05:30"),
            now=late_now,
        )
    )

    def fail_delay(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("delay timeout")

    out_late, warns_late = next_bus.run_with_warnings(
        NextBusWhatIfInput(
            top_journeys=scored_late,
            journeys=[j_late],
            now=late_now,
            constraints=Constraints(arrive_by="2026-11-10T23:45:00+05:30"),
            weights=Weights(),
            offsets=[0, 20, "peak", "after_peak"],
        ),
        model_client=ModelClient(
            use_stub_overrides={"delay": False},
            http_client=httpx.Client(transport=httpx.MockTransport(fail_delay)),
        ),
    )
    assert "delay_endpoint_fallback_stub" in warns_late
    assert "what_if_insufficient_schedule_for_slot" in warns_late
    plus_20 = next(w for w in out_late.what_if if w.label == "Leave +20 min")
    assert plus_20.available is False  # 23:10 is outside simulated 05:00..23:00 service
    assert plus_20.meets_deadline is False
    leave_now = next(w for w in out_late.what_if if w.label == "Leave now")
    assert leave_now.available is True
    assert leave_now.meets_deadline is True
    assert out_late.is_simulated is True

    # 2. Live departure provider HTTP error & invalid JSON schema fall back to schedule
    dep1 = _make_bus_candidate("j_d1", "PUN:125", "PUN:125_0805_01", "2026-11-10T08:05:00+05:30", "2026-11-10T08:43:00+05:30")
    dep2 = _make_bus_candidate("j_d2", "PUN:125", "PUN:125_0815_02", "2026-11-10T08:15:00+05:30", "2026-11-10T08:53:00+05:30")
    scored_pair = scoring.run(ScoringInput(journeys=[dep1, dep2], constraints=Constraints(), now="2026-11-10T08:00:00+05:30"))

    def fail_live(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"detail": "feed down"})

    live_err_provider = HTTPLiveDepartureProvider(
        live_url="http://live.local",
        use_stub=False,
        http_client=httpx.Client(transport=httpx.MockTransport(fail_live)),
    )
    out_live_err, warns_live_err = next_bus.run_with_warnings(
        NextBusWhatIfInput(
            top_journeys=scored_pair,
            journeys=[dep1, dep2],
            now="2026-11-10T08:00:00+05:30",
            constraints=Constraints(),
            weights=Weights(),
        ),
        live_provider=live_err_provider,
    )
    assert "live_transit_unavailable_fallback_schedule" in warns_live_err
    assert out_live_err.next_bus_advice is not None
    assert out_live_err.next_bus_advice.reason_code == "estimate_from_schedule"
    assert out_live_err.next_bus_advice.is_live is False

    def bad_live(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"departures": [{"trip_id": "PUN:125_0805_01", "arrives_in_min": -10}]})

    live_bad_provider = HTTPLiveDepartureProvider(
        live_url="http://live.local",
        use_stub=False,
        http_client=httpx.Client(transport=httpx.MockTransport(bad_live)),
    )
    out_live_bad, warns_live_bad = next_bus.run_with_warnings(
        NextBusWhatIfInput(
            top_journeys=scored_pair,
            journeys=[dep1, dep2],
            now="2026-11-10T08:00:00+05:30",
            constraints=Constraints(),
            weights=Weights(),
        ),
        live_provider=live_bad_provider,
    )
    assert "live_transit_unavailable_fallback_schedule" in warns_live_bad
    assert out_live_bad.next_bus_advice is not None

    # 3. Compatible with Agent 7 DecisionInput
    dec_out = decision.run(
        DecisionInput(
            scored_journeys=scored_pair,
            journeys=[dep1, dep2],
            constraints=Constraints(),
            weights=Weights(),
            what_if=out_live_err.what_if,
            next_bus_advice=out_live_err.next_bus_advice,
        )
    )
    assert len(dec_out.ranked) >= 1


def _make_decision_journey(
    journey_id: str,
    *,
    modes: list[str] | None = None,
    time_min_p50: float = 25.0,
    total_cost_inr: float = 30.0,
    walk_m: int = 400,
    crowd_score: float = 0.35,
    safety_score: float = 0.85,
    p_on_time: float = 0.88,
    departure_iso: str | None = "2026-11-10T08:05:00+05:30",
    transfers: int = 0,
) -> tuple[Journey, ScoredJourney]:
    use_modes = modes or ["bus"]
    dep_dt = datetime.fromisoformat(departure_iso) if departure_iso else datetime.fromisoformat("2026-11-10T08:05:00+05:30")
    per_leg_min = time_min_p50 / len(use_modes)
    legs: list[Leg] = []
    cur_dt = dep_dt
    for idx, m in enumerate(use_modes):
        next_dt = cur_dt + timedelta(minutes=per_leg_min)
        legs.append(
            Leg(
                leg_id=f"{journey_id}_leg_{idx}",
                mode="walk" if m == "walk" else ("bus" if m == "bus" else ("metro" if m == "metro" else m)),
                from_loc=LocationPoint(name="Swargate" if idx == 0 else f"Mid-{idx}"),
                to_loc=LocationPoint(name="Deccan" if idx == len(use_modes) - 1 else f"Mid-{idx + 1}"),
                depart=cur_dt,
                arrive=next_dt,
                distance_m=int(walk_m if m == "walk" else 1500),
                route_id=f"R-{idx}" if m in {"bus", "metro"} else None,
            )
        )
        cur_dt = next_dt
    if departure_iso is None:
        # Journey without legs cannot yield departure_time for arrive_by check
        legs = []
    journey = Journey(
        journey_id=journey_id,
        city="pune",
        legs=legs,
        transfers=transfers,
        scheduled_total_min=time_min_p50,
    )
    scored = ScoredJourney(
        journey_id=journey_id,
        metrics=JourneyMetrics(
            time_min_p50=time_min_p50,
            time_min_p90=round(time_min_p50 + 5.0, 2),
            p_on_time=p_on_time,
            total_cost_inr=total_cost_inr,
            crowd_level="Medium",
            crowd_score=crowd_score,
            seat_chance=0.7,
            safety_score=safety_score,
            walk_m=int(walk_m),
        ),
        model_versions={"eta": "eta-test", "crowd": "crowd-test"},
    )
    return journey, scored


def test_agent7_hard_constraints_and_fallbacks():
    j_bus, s_bus = _make_decision_journey(
        "j_bus", modes=["walk", "bus"], time_min_p50=25.0, total_cost_inr=25.0, walk_m=450.0, departure_iso="2026-11-10T08:05:00+05:30"
    )
    j_metro, s_metro = _make_decision_journey(
        "j_metro", modes=["walk", "metro"], time_min_p50=20.0, total_cost_inr=35.0, walk_m=400.0, departure_iso="2026-11-10T08:10:00+05:30"
    )
    j_walk_far, s_walk_far = _make_decision_journey(
        "j_walk_far", modes=["walk", "bus"], time_min_p50=22.0, total_cost_inr=20.0, walk_m=1500.0
    )
    j_costly, s_costly = _make_decision_journey(
        "j_costly", modes=["cab"], time_min_p50=15.0, total_cost_inr=180.0, walk_m=50.0
    )
    j_late, s_late = _make_decision_journey(
        "j_late", modes=["bus"], time_min_p50=45.0, total_cost_inr=20.0, walk_m=200.0, departure_iso="2026-11-10T08:15:00+05:30"
    )
    j_nodep, s_nodep = _make_decision_journey(
        "j_nodep", modes=["bus"], time_min_p50=15.0, total_cost_inr=20.0, walk_m=200.0, departure_iso=None
    )

    journeys = {j.journey_id: j for j in [j_bus, j_metro, j_walk_far, j_costly, j_late, j_nodep]}
    scored = [s_bus, s_metro, s_walk_far, s_costly, s_late, s_nodep]

    # 1. modes_allowed filter
    passed_modes, removed_modes, _ = decision.filter_hard_constraints(
        [s_bus, s_metro], journeys, Constraints(modes_allowed=["bus"])
    )
    assert [s.journey_id for s in passed_modes] == ["j_bus"]
    assert removed_modes[0].reason == "mode_not_allowed"

    # 2. Combined constraints (budget + walk + modes + arrive_by + missing departure)
    passed_all, removed_all, _ = decision.filter_hard_constraints(
        scored,
        journeys,
        Constraints(
            modes_allowed=["bus", "metro"],
            max_cost_inr=40.0,
            max_walk_m=800,
            arrive_by="2026-11-10T08:40:00+05:30",
        ),
    )
    assert [s.journey_id for s in passed_all] == ["j_bus", "j_metro"]
    reason_map = {r.journey_id: r.reason for r in removed_all}
    assert reason_map["j_costly"] == "mode_not_allowed"
    assert reason_map["j_walk_far"] == "exceeds_max_walk"
    assert reason_map["j_late"] == "late_arrival"
    assert reason_map["j_nodep"] == "missing_departure_for_deadline"

    # 3. Invalid / non-finite metric rejection
    s_bad = s_bus.model_copy(deep=True)
    s_bad.journey_id = "j_bad"
    s_bad.metrics.time_min_p50 = float("nan")
    passed_bad, removed_bad, _ = decision.filter_hard_constraints([s_bad], {"j_bad": j_bus}, Constraints())
    assert passed_bad == []
    assert removed_bad[0].reason == "invalid_or_missing_metrics"

    # 4. Zero-valid behavior: strict unavailable vs closest fallback
    strict_out, strict_warns = decision.run_with_warnings(
        DecisionInput(
            scored_journeys=[s_costly],
            journeys=[j_costly],
            constraints=Constraints(max_cost_inr=50.0, max_walk_m=1000),
            weights=Weights(),
            allow_closest_fallback=False,
        )
    )
    assert strict_out.status == "unavailable"
    assert strict_out.ranked == []
    assert "no_routes_passed_filters" in strict_warns
    assert strict_out.facts.get("failed_constraints")

    fallback_out = decision.run(
        DecisionInput(
            scored_journeys=[s_costly],
            journeys=[j_costly],
            constraints=Constraints(max_cost_inr=50.0, max_walk_m=1000),
            weights=Weights(),
            allow_closest_fallback=True,
        )
    )
    assert fallback_out.status == "no_feasible_routes"
    assert len(fallback_out.ranked) == 1
    assert "over your Rs 50 limit" in fallback_out.explanation_text

    # 5. Empty candidates -> unavailable
    empty_out = decision.run(DecisionInput(scored_journeys=[], journeys=[], constraints=Constraints(), weights=Weights()))
    assert empty_out.status == "unavailable"
    assert empty_out.ranked == []


def test_agent7_pareto_normalization_scoring_and_tiebreak():
    # Equal journeys are never dominated by each other
    j_eq1, s_eq1 = _make_decision_journey("j_eq1", time_min_p50=25.0, total_cost_inr=30.0, walk_m=400.0, crowd_score=0.3, safety_score=0.9, p_on_time=0.9)
    j_eq2, s_eq2 = _make_decision_journey("j_eq2", time_min_p50=25.0, total_cost_inr=30.0, walk_m=400.0, crowd_score=0.3, safety_score=0.9, p_on_time=0.9)
    # Strictly dominated by j_eq1 across every metric
    j_dom, s_dom = _make_decision_journey("j_dom", time_min_p50=35.0, total_cost_inr=45.0, walk_m=600.0, crowd_score=0.6, safety_score=0.7, p_on_time=0.7)

    front, removed = decision.pareto_filter([s_eq2, s_eq1, s_dom], journeys_by_id={"j_eq1": j_eq1, "j_eq2": j_eq2, "j_dom": j_dom})
    assert {s.journey_id for s in front} == {"j_eq1", "j_eq2"}
    assert [r.journey_id for r in removed] == ["j_dom"]
    assert removed[0].reason == "pareto_dominated"

    # Normalization edge cases: lower/higher better, equal values -> 1.0, None -> None
    assert decision.normalize_metric_values([10.0, 20.0, 30.0], higher_is_better=False) == [1.0, 0.5, 0.0]
    assert decision.normalize_metric_values([10.0, 20.0, 30.0], higher_is_better=True) == [0.0, 0.5, 1.0]
    assert decision.normalize_metric_values([15.0, 15.0], higher_is_better=False) == [1.0, 1.0]
    assert decision.normalize_metric_values([10.0, None, 30.0], higher_is_better=False) == [1.0, None, 0.0]

    # Deterministic tie-breaking independent of input order (j_eq1 < j_eq2)
    scored_ties = decision.compute_weighted_scores_with_contributions([s_eq2, s_eq1], Weights())
    assert [s.journey_id for s, _, _ in scored_ties] == ["j_eq1", "j_eq2"]
    assert scored_ties[0][1] == scored_ties[1][1]
    assert set(scored_ties[0][2].keys()) == {"time", "cost", "walk", "crowd", "safety", "on_time"}

    # Missing metric weight renormalization (no division by zero, sums over active weights)
    scored_missing = decision.compute_weighted_scores_with_contributions(
        [s_eq1, s_dom],
        Weights(time=0.5, cost=0.5, walk=0.0, crowd=0.0, safety=0.0, on_time=0.0),
        override_metrics={"j_eq1": {"cost": None}, "j_dom": {"cost": None}},
    )
    assert scored_missing[0][0].journey_id == "j_eq1"
    assert scored_missing[0][1] == 1.0
    assert scored_missing[1][1] == 0.0


def test_agent7_rank_model_edge_cases_and_llm_explain():
    j_fast, s_fast = _make_decision_journey("j_fast", time_min_p50=18.0, total_cost_inr=35.0, walk_m=450.0, p_on_time=0.90)
    j_cheap, s_cheap = _make_decision_journey("j_cheap", time_min_p50=26.0, total_cost_inr=15.0, walk_m=300.0, p_on_time=0.85)
    j_blocked, s_blocked = _make_decision_journey("j_blocked", time_min_p50=10.0, total_cost_inr=300.0, walk_m=100.0, p_on_time=0.95)

    # 1. Mocked rank model reorders valid journeys, ignores unexpected/duplicate IDs, preserves model version
    def rank_ok(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/predict/rank")
        return httpx.Response(
            200,
            json={
                "items": [
                    {"item_id": "j_unexpected", "journey_id": "j_unexpected", "personalized_score": 0.99, "model_version": "rank-remote-v2"},
                    {"item_id": "j_cheap", "journey_id": "j_cheap", "personalized_score": 0.95, "model_version": "rank-remote-v2"},
                    {"item_id": "j_cheap", "journey_id": "j_cheap", "personalized_score": 0.10, "model_version": "rank-remote-v2"},
                    {"item_id": "j_fast", "journey_id": "j_fast", "personalized_score": 0.72, "model_version": "rank-remote-v2"},
                ]
            },
        )

    client_ok = ModelClient(
        base_url="http://models.local",
        use_stub_overrides={"rank": False},
        http_client=httpx.Client(transport=httpx.MockTransport(rank_ok)),
    )
    out_rank, warns_rank = decision.run_with_warnings(
        DecisionInput(
            scored_journeys=[s_fast, s_cheap, s_blocked],
            journeys=[j_fast, j_cheap, j_blocked],
            constraints=Constraints(max_cost_inr=60.0),
            weights=Weights(),
            language="en",
        ),
        model_client=client_ok,
    )
    assert out_rank.ranked[0].journey_id == "j_cheap"
    assert "j_blocked" not in [r.journey_id for r in out_rank.ranked]
    assert out_rank.model_versions.get("rank") == "rank-remote-v2"
    assert "rank_missing_correlation_id_ignored" in warns_rank
    assert "rank_duplicate_response_ignored" in warns_rank
    assert out_rank.facts["journey_id"] == "j_cheap"
    assert out_rank.facts["total_cost_inr"] == 15.0

    # 2. Invalid personalized score & missing journey fall back cleanly to stub
    def rank_bad_score(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "items": [
                    {"item_id": "j_fast", "journey_id": "j_fast", "personalized_score": 1.5, "model_version": "rank-v2"},
                ]
            },
        )

    client_bad = ModelClient(
        base_url="http://models.local",
        use_stub_overrides={"rank": False},
        http_client=httpx.Client(transport=httpx.MockTransport(rank_bad_score)),
    )
    out_bad, warns_bad = decision.run_with_warnings(
        DecisionInput(scored_journeys=[s_fast, s_cheap], journeys=[j_fast, j_cheap], constraints=Constraints(), weights=Weights()),
        model_client=client_bad,
    )
    assert "rank_invalid_output_fallback_stub" in warns_bad
    assert "rank_missing_prediction_fallback_stub" in warns_bad
    assert len(out_bad.ranked) == 2

    # 3. Rank endpoint HTTP failure falls back cleanly to stub
    def rank_err(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="unavailable")

    client_err = ModelClient(
        base_url="http://models.local",
        use_stub_overrides={"rank": False},
        http_client=httpx.Client(transport=httpx.MockTransport(rank_err)),
    )
    out_err, warns_err = decision.run_with_warnings(
        DecisionInput(scored_journeys=[s_fast, s_cheap], journeys=[j_fast, j_cheap], constraints=Constraints(), weights=Weights()),
        model_client=client_err,
    )
    assert "rank_endpoint_fallback_stub" in warns_err
    assert out_err.model_versions.get("rank") == "rank-v0.1.0-stub"

    # 4. Multilingual deterministic explanations (en, hi, mr) preserve verified facts only
    for lang in ("en", "hi", "mr"):
        lang_out = decision.run(
            DecisionInput(scored_journeys=[s_fast, s_cheap], journeys=[j_fast, j_cheap], constraints=Constraints(), weights=Weights(), language=lang)
        )
        assert decision.verify_explanation_numbers(lang_out.explanation_text, lang_out.facts_numbers)

    # 5. Optional LLMExplainClient: valid verified JSON schema accepted; unverified numbers rejected
    def llm_valid(_request: httpx.Request) -> httpx.Response:
        content = json.dumps({"explanation_text": "Fastest option takes 18 minutes and costs Rs 35 with 450 m walk."})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    llm_ok_client = LLMExplainClient(
        api_key="test-key",
        base_url="http://llm.local/v1",
        http_client=httpx.Client(transport=httpx.MockTransport(llm_valid)),
    )
    out_llm_ok, warns_llm_ok = decision.run_with_warnings(
        DecisionInput(scored_journeys=[s_fast], journeys=[j_fast], constraints=Constraints(), weights=Weights(), language="en"),
        llm_explain_client=llm_ok_client,
    )
    assert "Fastest option takes 18 minutes" in out_llm_ok.explanation_text
    assert "llm_explanation_fallback_deterministic" not in warns_llm_ok

    def llm_hallucinated(_request: httpx.Request) -> httpx.Response:
        content = json.dumps({"explanation_text": "Takes 5 minutes and costs Rs 999!"})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    llm_bad_client = LLMExplainClient(
        api_key="test-key",
        base_url="http://llm.local/v1",
        http_client=httpx.Client(transport=httpx.MockTransport(llm_hallucinated)),
    )
    out_llm_bad, warns_llm_bad = decision.run_with_warnings(
        DecisionInput(scored_journeys=[s_fast], journeys=[j_fast], constraints=Constraints(), weights=Weights(), language="en"),
        llm_explain_client=llm_bad_client,
    )
    assert "llm_explanation_fallback_deterministic" in warns_llm_bad
    assert "999" not in out_llm_bad.explanation_text
    assert decision.verify_explanation_numbers(out_llm_bad.explanation_text, out_llm_bad.facts_numbers)

    def llm_timeout(_request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("timed out")

    llm_timeout_client = LLMExplainClient(
        api_key="test-key",
        base_url="http://llm.local/v1",
        http_client=httpx.Client(transport=httpx.MockTransport(llm_timeout)),
    )
    out_llm_to, warns_llm_to = decision.run_with_warnings(
        DecisionInput(scored_journeys=[s_fast], journeys=[j_fast], constraints=Constraints(), weights=Weights(), language="en"),
        llm_explain_client=llm_timeout_client,
    )
    assert "llm_explanation_fallback_deterministic" in warns_llm_to
    assert out_llm_to.explanation_text


def test_agent7_orchestrator_and_fastapi_integration():
    resp = orchestrator.run(
        PlanRequest(
            request_id="req_agent7_orch",
            text="Hinjewadi Phase 1 to COEP by bus under 60 rupees",
            language_hint="en",
            now="2026-11-10T08:00:00+05:30",
        )
    )
    assert resp.status == "ok"
    assert resp.decision_status in {"ok", "no_feasible_routes"}
    assert len(resp.recommendations) >= 1
    assert "rank" in resp.model_versions
    assert resp.facts.get("journey_id") == resp.recommendations[0].journey.journey_id

    app = create_app()
    client = TestClient(app)
    api_resp = client.post(
        "/v1/plan",
        json={
            "request_id": "req_agent7_api",
            "text": "Hinjewadi Phase 1 to COEP",
            "language_hint": "hi",
            "now": "2026-11-10T08:00:00+05:30",
        },
    )
    assert api_resp.status_code == 200
    body = api_resp.json()
    assert body["decision_status"] == "ok"
    assert body["facts"]["journey_id"] == body["recommendations"][0]["journey"]["journey_id"]
    assert "rank" in body["model_versions"]


@pytest.fixture(autouse=True)
def _isolate_feedback_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests isolated from the developer's local data/feedback.sqlite3 database."""
    monkeypatch.setenv("FEEDBACK_DB_PATH", str(tmp_path / "test_feedback.sqlite3"))


def test_agent9_sqlite_persistence_restart_dedupe_and_anonymization(tmp_path: Path) -> None:
    db_path = tmp_path / "nested" / "agent9_feedback.sqlite3"
    assert not db_path.exists()

    # 1. Auto-initializes missing DB & table; idempotent repeated initialization
    repo = SQLiteFeedbackRepository(db_path=db_path)
    assert db_path.exists()
    repo.initialize()

    # Verify table schema contains strictly anonymized fields (no PII columns)
    with sqlite3.connect(db_path) as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(feedback_observations)").fetchall()}
    assert cols == {"id", "route_id", "stop_id", "observed_at", "crowd", "could_board", "source", "created_at"}
    assert not (cols & {"user_id", "name", "phone", "email", "device_id", "text", "audio_url"})

    # 2. Empty DB response
    svc1 = FeedbackAndMonitoringService(db_path=db_path)
    empty_report = svc1.get_monitoring_report()
    assert empty_report.status == "empty"
    assert empty_report.alerts == []
    assert empty_report.summary["total_observations"] == 0
    assert empty_report.is_live_transit is False

    # 3. Validation rejects invalid crowd, blank identifiers, PII-like values, and extra personal fields
    for bad_payload in (
        {"route_id": "PUN:125", "stop_id": "PUN:S_1", "time": "2026-11-10T08:00:00+05:30", "crowd": "Bogus", "could_board": True},
        {"route_id": "   ", "stop_id": "PUN:S_1", "time": "2026-11-10T08:00:00+05:30", "crowd": "Low", "could_board": True},
        {"route_id": "user@example.com", "stop_id": "PUN:S_1", "time": "2026-11-10T08:00:00+05:30", "crowd": "Low", "could_board": True},
        {"route_id": "PUN:125", "stop_id": "PUN:S_1", "time": "2026-11-10T08:00:00+05:30", "crowd": "Low", "could_board": True, "user_id": "u_1"},
        {"route_id": "PUN:125", "stop_id": "PUN:S_1", "time": "2026-11-10T08:00:00+05:30", "crowd": "Low", "could_board": True, "phone": "9999999999"},
    ):
        with pytest.raises(ValueError):
            CrowdFeedback.model_validate(bad_payload)

    # 4. Timestamp normalization (UTC -> IST) & deduplication on accidental retry
    row1, created1 = svc1.save_feedback_with_status(
        {
            "route_id": "PUN:125",
            "stop_id": "PUN:S_2231",
            "time": "2026-11-10T02:40:00+00:00",  # 08:10:00+05:30
            "crowd": "High",
            "could_board": False,
        }
    )
    assert created1 is True
    assert row1["time"] == "2026-11-10T08:10:00+05:30"
    assert set(row1.keys()) == {"route_id", "stop_id", "time", "crowd", "could_board"}

    _dup, created_dup = svc1.save_feedback_with_status(
        {
            "route_id": "PUN:125",
            "stop_id": "PUN:S_2231",
            "time": "2026-11-10T08:10:00+05:30",
            "crowd": "High",
            "could_board": False,
        }
    )
    assert created_dup is False

    svc1.save_feedback(
        {
            "route_id": "PUN:125",
            "stop_id": "PUN:S_2231",
            "time": "2026-11-10T08:20:00+05:30",
            "crowd": "Packed",
            "could_board": True,
        }
    )

    # 5. Restart simulation: create brand-new repository & service pointing at same SQLite file
    svc2 = FeedbackAndMonitoringService(db_path=db_path)
    records = svc2.get_feedback_records()
    assert len(records) == 2
    assert records[0]["time"] == "2026-11-10T08:10:00+05:30"
    assert records[1]["crowd"] == "Packed"


def test_agent9_aggregation_alerts_and_thresholds(tmp_path: Path) -> None:
    db_path = tmp_path / "agg_feedback.sqlite3"
    svc = FeedbackAndMonitoringService(
        db_path=db_path,
        config=MonitoringConfig(
            min_observations_for_alert=2,
            high_crowd_ratio_threshold=0.60,
            could_not_board_count_threshold=2,
        ),
    )

    # 1. Single severe report must NOT raise a persistent problem alert
    svc.save_feedback(
        {
            "route_id": "MUM:A1",
            "stop_id": "MUM:S_10",
            "time": "2026-11-10T09:00:00+05:30",
            "crowd": "Packed",
            "could_board": False,
        }
    )
    single_report = svc.get_monitoring_report()
    assert single_report.status == "ok"
    assert single_report.summary["total_observations"] == 1
    assert single_report.alerts == []

    # 2. Additional reports cross thresholds -> deduplicated high-crowd & unable-to-board alerts
    svc.save_feedback(
        {
            "route_id": "MUM:A1",
            "stop_id": "MUM:S_10",
            "time": "2026-11-10T09:05:00+05:30",
            "crowd": "High",
            "could_board": False,
        }
    )
    svc.save_feedback(
        {
            "route_id": "MUM:A1",
            "stop_id": "MUM:S_10",
            "time": "2026-11-10T09:10:00+05:30",
            "crowd": "High",
            "could_board": False,
        }
    )
    svc.save_feedback(
        {
            "route_id": "PUN:50",
            "stop_id": "PUN:S_3301",
            "time": "2026-11-10T09:15:00+05:30",
            "crowd": "Seated",
            "could_board": True,
        }
    )

    report = svc.get_monitoring_report()
    summary = report.summary
    assert summary["total_observations"] == 4
    assert summary["high_crowd_count"] == 3
    assert summary["could_not_board_count"] == 3
    assert summary["is_live_transit"] is False
    assert summary["source"] == "user_submitted"
    assert summary["by_route"]["MUM:A1"]["count"] == 3
    assert summary["by_route"]["MUM:A1"]["high_crowd_count"] == 3
    assert summary["by_stop"]["MUM:S_10"]["could_not_board_count"] == 3
    assert summary["by_route"]["PUN:50"]["boarded_rate"] == 1.0

    # Exactly 1 alert per condition (no duplicates)
    alert_keys = [(a.type, a.route_id, a.stop_id, a.source) for a in report.alerts]
    assert len(alert_keys) == len(set(alert_keys)) == 2
    assert any(a.type == "repeated_unable_to_board" and a.route_id == "MUM:A1" and a.stop_id == "MUM:S_10" for a in report.alerts)
    assert any(a.type == "persistent_high_crowd" and a.route_id == "MUM:A1" and a.stop_id == "MUM:S_10" for a in report.alerts)
    assert all(a.observation_count == 3 and a.reason for a in report.alerts)

    # 3. Filtering by route, stop, and time range
    pune_only = svc.get_monitoring_report(route_id="PUN:50")
    assert pune_only.summary["total_observations"] == 1
    assert pune_only.alerts == []

    since_report = svc.get_monitoring_report(since=datetime.fromisoformat("2026-11-10T09:12:00+05:30"))
    assert since_report.summary["total_observations"] == 1
    assert list(since_report.summary["by_route"].keys()) == ["PUN:50"]


def test_agent9_api_persistence_errors_and_planning_isolation(tmp_path: Path) -> None:
    db_path = tmp_path / "api_restart.sqlite3"

    # App instance 1: GET /v1/monitor starts empty; POST /v1/feedback persists observations
    app1 = create_app(feedback_service=FeedbackAndMonitoringService(db_path=db_path))
    client1 = TestClient(app1)

    empty_mon = client1.get("/v1/monitor")
    assert empty_mon.status_code == 200
    assert empty_mon.json()["status"] == "empty"
    assert empty_mon.json()["is_live_transit"] is False

    # Rejects PII / extra personal fields via HTTP 422
    pii_res = client1.post(
        "/v1/feedback",
        json={
            "route_id": "PUN:114",
            "stop_id": "PUN:S_3301",
            "time": "2026-11-10T08:00:00+05:30",
            "crowd": "High",
            "could_board": False,
            "user_id": "u_secret",
        },
    )
    assert pii_res.status_code == 422

    r1 = client1.post(
        "/v1/feedback",
        json={
            "route_id": "PUN:114",
            "stop_id": "PUN:S_3301",
            "time": "2026-11-10T08:00:00+05:30",
            "crowd": "Packed",
            "could_board": False,
        },
    )
    assert r1.status_code == 200
    assert r1.json()["feedback_saved"] is True

    # App instance 2 (restart simulation) receives second observation & sees all persisted data via GET /v1/monitor
    app2 = create_app(feedback_service=FeedbackAndMonitoringService(db_path=db_path))
    client2 = TestClient(app2)

    r2 = client2.post(
        "/v1/feedback",
        json={
            "route_id": "PUN:114",
            "stop_id": "PUN:S_3301",
            "time": "2026-11-10T08:06:00+05:30",
            "crowd": "High",
            "could_board": False,
        },
    )
    assert r2.status_code == 200

    mon2 = client2.get("/v1/monitor")
    assert mon2.status_code == 200
    body2 = mon2.json()
    assert body2["status"] == "ok"
    assert body2["is_live_transit"] is False
    assert body2["summary"]["total_observations"] == 2
    assert any(a["route_id"] == "PUN:114" and a["stop_id"] == "PUN:S_3301" for a in body2["alerts"])

    # Database failure handling: does NOT crash /v1/plan or /health, and /v1/feedback never lies
    broken_blocker = tmp_path / "blocker_file"
    broken_blocker.write_text("not a directory", encoding="utf-8")
    broken_db_path = broken_blocker / "feedback.sqlite3"

    app_broken = create_app(feedback_service=FeedbackAndMonitoringService(db_path=broken_db_path))
    client_broken = TestClient(app_broken)

    fb_fail = client_broken.post(
        "/v1/feedback",
        json={
            "route_id": "PUN:114",
            "stop_id": "PUN:S_3301",
            "time": "2026-11-10T08:15:00+05:30",
            "crowd": "Low",
            "could_board": True,
        },
    )
    assert fb_fail.status_code == 503

    mon_broken = client_broken.get("/v1/monitor")
    assert mon_broken.status_code == 200
    assert mon_broken.json()["status"] == "degraded"
    assert "feedback_storage_unavailable" in mon_broken.json()["warnings"]

    health_broken = client_broken.get("/health")
    assert health_broken.status_code == 200
    assert health_broken.json()["feedback_storage_ok"] is False

    plan_ok = client_broken.post(
        "/v1/plan",
        json={
            "request_id": "req_plan_with_broken_fb_db",
            "text": "Hinjewadi Phase 1 to COEP",
            "language_hint": "en",
            "now": "2026-11-10T08:00:00+05:30",
        },
    )
    assert plan_ok.status_code == 200
    assert plan_ok.json()["status"] == "ok"
    assert len(plan_ok.json()["recommendations"]) >= 1

    # Direct repository error raised on unreadable path
    with pytest.raises(FeedbackStorageError):
        SQLiteFeedbackRepository(db_path=broken_db_path)


# ---------------------------------------------------------------------------
# Phase 6 Final Project Integration Audit (Tests A-I & Contract Sync)
# ---------------------------------------------------------------------------


def test_audit_contracts_and_openapi_synced() -> None:
    contracts_dir = Path("contracts")
    expected = generate_contract_schemas()
    assert len(expected) == 18
    for name, schema in expected.items():
        path = contracts_dir / f"{name}.json"
        assert path.exists(), f"Missing exported contract schema: {path}"
        assert json.loads(path.read_text(encoding="utf-8")) == schema

    app = create_app()
    client = TestClient(app)

    docs_res = client.get("/docs")
    assert docs_res.status_code == 200
    assert "Swagger UI" in docs_res.text

    openapi_res = client.get("/openapi.json")
    assert openapi_res.status_code == 200
    live_spec = openapi_res.json()
    for ep_path in ("/health", "/v1/plan", "/v1/book", "/v1/feedback", "/v1/monitor"):
        assert ep_path in live_spec["paths"]
    assert "get" in live_spec["paths"]["/v1/monitor"]
    assert "post" in live_spec["paths"]["/v1/monitor"]

    exported_spec = json.loads(Path("exports/openapi.json").read_text(encoding="utf-8"))
    assert exported_spec == live_spec


def test_audit_e2e_complete_clarify_and_infeasible() -> None:
    app = create_app()
    client = TestClient(app)

    # Test A: Complete successful end-to-end journey
    res_a = client.post(
        "/v1/plan",
        json={
            "request_id": "audit_test_a",
            "user_id": "u_audit",
            "input_type": "text",
            "text": "I have Rs 100, need to reach college by 9 AM, and don't want to walk much",
            "language_hint": "en",
            "user_location": {"lat": 18.5913, "lon": 73.7389},
            "now": "2026-11-10T07:40:00+05:30",
        },
    )
    assert res_a.status_code == 200
    body_a = res_a.json()
    assert body_a["status"] == "ok"
    assert body_a["decision_status"] == "ok"
    assert len(body_a["recommendations"]) >= 1
    top = body_a["recommendations"][0]
    assert top["metrics"]["total_cost_inr"] <= 100.0
    assert top["metrics"]["walk_m"] <= 500
    assert top["journey"]["first_mile"] is not None
    assert top["journey"]["last_mile"] is not None
    for model_name in ("crowd", "delay", "safety", "fare", "lastmile", "rank"):
        assert model_name in body_a["model_versions"]
    assert body_a["next_bus_advice"] is not None
    assert len(body_a["what_if"]) == 4
    assert body_a["facts"]["journey_id"] == top["journey"]["journey_id"]
    allowed_fact_nums = set(decision.extract_numbers(json.dumps(body_a["facts"])))
    allowed_fact_nums.update(decision.extract_numbers(json.dumps(body_a["next_bus_advice"])))
    assert decision.verify_explanation_numbers(
        body_a["explanation_text"],
        sorted(allowed_fact_nums),
    )
    assert "routes_are_simulated" in body_a["warnings"]

    # Test B: Missing/unresolved origin asks for clarification & stops before routing
    res_b = client.post(
        "/v1/plan",
        json={
            "request_id": "audit_test_b",
            "text": "from Baner to COEP",
            "user_location": {"lat": 18.5913, "lon": 73.7389},
            "now": "2026-11-10T07:40:00+05:30",
        },
    )
    assert res_b.status_code == 200
    body_b = res_b.json()
    assert body_b["status"] == "clarify"
    assert body_b["recommendations"] == []
    assert body_b["clarification_question"]

    # Test C: Impossible constraints report transparent no_feasible_routes
    res_c = client.post(
        "/v1/plan",
        json={
            "request_id": "audit_test_c",
            "text": "Hinjewadi Phase 1 to COEP under Rs 1",
            "now": "2026-11-10T07:40:00+05:30",
        },
    )
    assert res_c.status_code == 200
    body_c = res_c.json()
    assert body_c["status"] == "ok"
    assert body_c["decision_status"] == "no_feasible_routes"
    assert "no_routes_passed_filters" in body_c["warnings"]
    assert "over your Rs 1 limit" in body_c["explanation_text"]


def test_audit_independent_model_and_provider_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    # Test D: Failure of any single remote ML model falls back safely with warning
    for failed_model in ("crowd", "delay", "eta", "fare", "safety", "rank"):
        def failing_transport(_req: httpx.Request) -> httpx.Response:
            return httpx.Response(503, json={"detail": "model down"})

        m_client = ModelClient(
            use_stub_overrides={failed_model: False},
            http_client=httpx.Client(transport=httpx.MockTransport(failing_transport)),
        )
        res = orchestrator.run(
            PlanRequest(
                request_id=f"audit_fail_{failed_model}",
                text="Hinjewadi Phase 1 to COEP",
                now="2026-11-10T07:40:00+05:30",
            ),
            model_client=m_client,
        )
        assert res.status == "ok"
        assert len(res.recommendations) >= 1
        assert f"{failed_model}_endpoint_fallback_stub" in res.warnings

    # Also fail-safe on lastmile model
    def failing_lm(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"detail": "lastmile down"})

    res_lm = orchestrator.run(
        PlanRequest(
            request_id="audit_fail_lastmile",
            text="Hinjewadi Phase 1 to COEP",
            now="2026-11-10T07:40:00+05:30",
        ),
        model_client=ModelClient(
            use_stub_overrides={"lastmile": False},
            http_client=httpx.Client(transport=httpx.MockTransport(failing_lm)),
        ),
    )
    assert res_lm.status == "ok"
    assert "lastmile_endpoint_fallback_stub" in res_lm.warnings

    # Test E: Optional external providers unavailable (OTP, OSM, Live Transit, ASR, LLM parse, LLM explain)
    monkeypatch.setenv("USE_STUB_ROUTING", "false")
    monkeypatch.setenv("OTP_URL", "http://otp.local")
    monkeypatch.setenv("USE_STUB_OSM", "false")
    monkeypatch.setenv("OSM_WALKING_URL", "http://osm.local")
    monkeypatch.setenv("USE_STUB_LIVE_TRANSIT", "false")
    monkeypatch.setenv("LIVE_TRANSIT_URL", "http://live.local")
    monkeypatch.setenv("USE_STUB_ASR", "false")
    monkeypatch.setenv("ASR_URL", "http://asr.local/transcribe")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_BASE_URL", "http://llm.local/v1")

    def always_down_post(self, url, *args, **kwargs):  # type: ignore[no-untyped-def]
        raise httpx.ConnectError(f"Simulated network outage for {url}")

    monkeypatch.setattr(httpx.Client, "post", always_down_post)

    # Voice plan -> ASR failure produces safe clarify response with ASR warning
    voice_res = orchestrator.run(
        PlanRequest(
            request_id="audit_voice_down",
            input_type="voice",
            audio_url="https://example.invalid/sample.wav",
            language_hint="en",
            now="2026-11-10T07:40:00+05:30",
        )
    )
    assert voice_res.status == "clarify"
    assert "asr_endpoint_failed_fallback" in voice_res.warnings

    # Text plan -> LLM parse + OTP + OSM + Live Transit + LLM explain all down -> deterministic fallback succeeds
    res_e = orchestrator.run(
        PlanRequest(
            request_id="audit_ext_down",
            text="Hinjewadi Phase 1 to COEP under Rs 100",
            now="2026-11-10T07:40:00+05:30",
        )
    )
    assert res_e.status == "ok"
    assert len(res_e.recommendations) >= 1
    assert "llm_parse_fallback_deterministic" in res_e.warnings
    assert "otp_unavailable_fallback_simulated" in res_e.warnings
    assert "osm_provider_unavailable_fallback_simulated" in res_e.warnings
    assert "live_transit_unavailable_fallback_schedule" in res_e.warnings
    assert "llm_explanation_fallback_deterministic" in res_e.warnings


def test_audit_booking_feedback_isolation_and_multilingual(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_path = tmp_path / "audit_full.sqlite3"
    app = create_app(feedback_service=FeedbackAndMonitoringService(db_path=db_path))
    client = TestClient(app)

    # Test F: Plan -> Book -> Validate QR -> Invalid/Restart checks
    plan_res = client.post(
        "/v1/plan",
        json={
            "request_id": "audit_req_1",
            "text": "Hinjewadi Phase 1 to COEP by bus under Rs 60",
            "language_hint": "en",
            "now": "2026-11-10T08:00:00+05:30",
        },
    )
    assert plan_res.status_code == 200
    recs = plan_res.json()["recommendations"]
    assert len(recs) >= 1
    jid = recs[0]["journey"]["journey_id"]
    unit_cost = recs[0]["metrics"]["total_cost_inr"]

    book_ok = client.post(
        "/v1/book",
        json={"user_id": "u_99", "journey_id": jid, "passengers": 3, "payment_mode": "demo"},
    )
    assert book_ok.status_code == 200
    book_data = book_ok.json()
    assert book_data["is_demo"] is True
    assert book_data["total_cost_inr"] == round(unit_cost * 3, 2)
    assert jid in book_data["ticket"]["qr_payload"]

    # Booking failure does not affect previously created booking
    bad_book = client.post(
        "/v1/book",
        json={"user_id": "u_99", "journey_id": "unknown_j_id", "passengers": 1, "payment_mode": "demo"},
    )
    assert bad_book.status_code == 404
    assert app.state.booking_service.get_booking(book_data["booking_id"]) is not None

    # Test G: Feedback submission + restart persistence + GET /v1/monitor
    for ts in ("2026-11-10T08:05:00+05:30", "2026-11-10T08:10:00+05:30"):
        fb = client.post(
            "/v1/feedback",
            json={
                "route_id": "PUN:50",
                "stop_id": "PUN:S_3301",
                "time": ts,
                "crowd": "Packed",
                "could_board": False,
            },
        )
        assert fb.status_code == 200
        assert fb.json()["feedback_saved"] is True

    # New app instance (restart simulation): bookings are in-memory (404), feedback is SQLite-persistent (ok)
    app_restarted = create_app(feedback_service=FeedbackAndMonitoringService(db_path=db_path))
    client_restarted = TestClient(app_restarted)
    book_after_restart = client_restarted.post(
        "/v1/book",
        json={"user_id": "u_99", "journey_id": jid, "passengers": 1, "payment_mode": "demo"},
    )
    assert book_after_restart.status_code == 404

    mon_after_restart = client_restarted.get("/v1/monitor")
    assert mon_after_restart.status_code == 200
    mon_body = mon_after_restart.json()
    assert mon_body["status"] == "ok"
    assert mon_body["summary"]["total_observations"] == 2
    assert mon_body["is_live_transit"] is False
    assert any(a["type"] == "repeated_unable_to_board" for a in mon_body["alerts"])

    # Test H: Next-Bus/Monitoring crash cannot block recommendations
    def crash_monitor(*_args, **_kwargs):
        raise RuntimeError("monitor crash")

    monkeypatch.setattr(next_bus, "run_with_warnings", crash_monitor)
    isolated_plan = client_restarted.post(
        "/v1/plan",
        json={
            "request_id": "audit_isolation",
            "text": "Hinjewadi Phase 1 to COEP",
            "now": "2026-11-10T08:00:00+05:30",
        },
    )
    assert isolated_plan.status_code == 200
    assert len(isolated_plan.json()["recommendations"]) >= 1
    assert "next_bus_failed_fallback" in isolated_plan.json()["warnings"]

    # Test I: Multilingual workflow (en, hi, mr) end-to-end
    monkeypatch.undo()
    for lang, query in (
        ("en", "Hinjewadi Phase 1 to COEP under Rs 100"),
        ("hi", "अंधेरी से दादर सिर्फ बस में 100 रुपये तक"),
        ("mr", "शिवाजीनगर पासून दगडूशेठ जवळ फक्त बस"),
    ):
        ml_res = client.post(
            "/v1/plan",
            json={
                "request_id": f"audit_lang_{lang}",
                "text": query,
                "language_hint": lang,
                "now": "2026-11-10T08:00:00+05:30",
            },
        )
        assert ml_res.status_code == 200
        ml_body = ml_res.json()
        assert ml_body["status"] == "ok"
        assert ml_body["language"] == lang
        assert len(ml_body["recommendations"]) >= 1
        assert ml_body["explanation_text"]
