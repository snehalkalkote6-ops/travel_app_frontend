"""Every fixture the frontend mock server uses parses with its Pydantic schema, survives a
serialise-and-reparse roundtrip, and validates against the exported JSON Schema in
contracts/agents/. The config fixture must also equal what the live /v1/config returns."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from app.core.config import Settings
from app.main import create_app
from app.schemas import (
    API_MODELS,
    Alert,
    AlertsResponse,
    BookingRequest,
    BookingResponse,
    BookingsListResponse,
    ConfigOut,
    DeleteMeOut,
    DeviceTokenIn,
    ErrorResponse,
    FeedbackRequest,
    FeedbackResponse,
    FinalResponse,
    PlacesSuggestResponse,
    PlanRequest,
    PreferencesIn,
    PreferencesOut,
    VoiceUploadResponse,
)
from app.schemas.common import StrictModel

ROOT = Path(__file__).resolve().parents[2]
API_FIXTURES = ROOT / "tests" / "fixtures" / "api"
CONTRACTS = ROOT / "contracts" / "agents"

# fixture file -> (Pydantic model, exported contract name)
FIXTURES: dict[str, tuple[type[StrictModel], str]] = {
    "plan_request_text": (PlanRequest, "plan_request"),
    "plan_request_form": (PlanRequest, "plan_request"),
    "plan_request_voice": (PlanRequest, "plan_request"),
    "plan_response_ok": (FinalResponse, "final_response"),
    "plan_response_clarify": (FinalResponse, "final_response"),
    "plan_response_error": (FinalResponse, "final_response"),
    "book_request": (BookingRequest, "booking_request"),
    "book_response": (BookingResponse, "booking_response"),
    "booking_detail": (BookingResponse, "booking_response"),
    "bookings_list": (BookingsListResponse, "bookings_list"),
    "feedback_request": (FeedbackRequest, "feedback_request"),
    "feedback_response": (FeedbackResponse, "feedback_response"),
    "config": (ConfigOut, "config"),
    "preferences": (PreferencesOut, "preferences"),
    "preferences_update": (PreferencesIn, "preferences_update"),
    "places_suggest": (PlacesSuggestResponse, "places_suggest"),
    "voice_upload": (VoiceUploadResponse, "voice_upload"),
    "alerts": (AlertsResponse, "alerts"),
    "alert_read": (Alert, "alert_read"),
    "device_token_request": (DeviceTokenIn, "device_token_request"),
    "delete_me_response": (DeleteMeOut, "delete_me_response"),
    "error_response": (ErrorResponse, "error_response"),
}


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((API_FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    return data


def test_every_fixture_file_is_covered() -> None:
    on_disk = {p.stem for p in API_FIXTURES.glob("*.json")}
    assert on_disk == set(FIXTURES), f"unmapped fixtures: {on_disk ^ set(FIXTURES)}"


def test_every_api_model_is_exported() -> None:
    for _, contract in FIXTURES.values():
        assert contract in API_MODELS or contract == "final_response", contract
        assert (CONTRACTS / f"{contract}.json").exists(), contract


@pytest.mark.parametrize("name", sorted(FIXTURES))
def test_fixture_parses_and_roundtrips(name: str) -> None:
    model, _ = FIXTURES[name]
    obj = model.model_validate(load(name))
    dumped = obj.model_dump(mode="json", by_alias=True)
    assert model.model_validate(dumped) == obj


@pytest.mark.parametrize("name", sorted(FIXTURES))
def test_fixture_matches_exported_json_schema(name: str) -> None:
    _, contract = FIXTURES[name]
    schema = json.loads((CONTRACTS / f"{contract}.json").read_text(encoding="utf-8"))
    errors = list(Draft202012Validator(schema).iter_errors(load(name)))
    assert not errors, "\n".join(f"{list(e.path)}: {e.message}" for e in errors)


# ------------------------------------------------------------------ the worked example


def test_plan_ok_tells_the_rs100_story() -> None:
    resp = FinalResponse.model_validate(load("plan_response_ok"))
    assert resp.status == "ok" and len(resp.recommendations) == 3
    best = resp.recommendations[0]
    bus_legs = [leg for leg in best.journey.legs if leg.mode == "bus"]
    assert [leg.route_short_name for leg in bus_legs] == ["125"]
    assert best.metrics.total_cost_inr <= 100
    assert all(r.metrics.total_cost_inr <= 100 for r in resp.recommendations)
    assert {"journey_id": "j_007", "reason": "over_budget"} in [
        r.model_dump() for r in resp.removed
    ]
    assert "Rs 120" in (resp.explanation_text or "") and "Rs 100" in (resp.explanation_text or "")
    # ranks ordered, scores descending
    assert [r.rank for r in resp.recommendations] == [1, 2, 3]
    scores = [r.score for r in resp.recommendations]
    assert scores == sorted(scores, reverse=True)
    # every recommendation arrives before the 09:00 deadline
    for r in resp.recommendations:
        assert r.journey.legs[-1].arrive.isoformat() <= "2026-11-10T09:00:00+05:30"


def test_plan_ok_has_display_fields_and_safety_factors() -> None:
    resp = FinalResponse.model_validate(load("plan_response_ok"))
    for rec in resp.recommendations:
        assert rec.journey.polyline  # O3
        assert rec.metrics.safety_factors is not None  # O4
        assert set(rec.metrics.safety_factors) >= {"lighting", "activity", "police_distance"}
        assert rec.model_versions and rec.model_versions["fare"] == "fare-v1-rto"
        for leg in rec.journey.legs:
            if leg.mode == "bus":
                assert leg.route_short_name
                assert leg.from_.stop_name and leg.from_.lat is not None
                assert leg.to.stop_name and leg.to.lon is not None
    advice = resp.next_bus_advice
    assert advice is not None and advice.decision == "wait" and len(advice.buses) == 3
    assert all(b.route_short_name == "125" for b in advice.buses)
    assert [w.label for w in resp.what_if] == ["Leave now", "Leave +20 min", "Peak", "After peak"]
    assert resp.latest_safe_departure is not None


def test_clarify_and_error_fixtures() -> None:
    clarify = FinalResponse.model_validate(load("plan_response_clarify"))
    assert clarify.status == "clarify" and clarify.clarification_question
    assert clarify.recommendations == []
    error = FinalResponse.model_validate(load("plan_response_error"))
    assert error.status == "error" and error.error is not None
    assert error.error.code == "routing_unavailable"


def test_feedback_fixture_carries_no_user_fields() -> None:
    raw = load("feedback_request")
    assert "user_id" not in json.dumps(raw) and "phone" not in json.dumps(raw)


def test_config_fixture_equals_live_default_config() -> None:
    with TestClient(create_app(Settings(_env_file=None))) as client:
        live = client.get("/v1/config").json()
    assert live == load("config")


@pytest.mark.parametrize(
    "name", ["plan_response_ok", "plan_response_clarify", "plan_response_error"]
)
def test_plan_response_fixtures_have_exactly_the_api_shape(name: str) -> None:
    """POST /v1/plan sends FinalResponse dumped by alias WITH nulls; the fixtures must match key
    for key, so the frontend mock server never drifts from the real API. Regenerate with:
    FinalResponse.model_validate(f).model_dump(mode="json", by_alias=True)."""
    data = load(name)
    assert data == FinalResponse.model_validate(data).model_dump(mode="json", by_alias=True)
