"""Schema validators: the Document 2 examples parse, and each rule from Backend Guide section 7
rejects what it should."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.schemas import (
    CONTRACT_MODELS,
    IST,
    City,
    FinalResponse,
    Journey,
    ParsedRequest,
    PlanRequest,
    ScoredJourney,
    Weights,
    city_from_id,
)
from app.schemas.journey import Leg

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    return data


# ----------------------------------------------------------------- Document 2 examples parse


@pytest.mark.parametrize("name", sorted(CONTRACT_MODELS))
def test_document2_example_parses(name: str) -> None:
    model = CONTRACT_MODELS[name]
    obj = model.model_validate(load(name))
    # serialising and re-parsing gives the same object (aliases such as "from" included)
    assert model.model_validate(obj.model_dump(mode="json", by_alias=True)) == obj


def test_plan_request_example_parses() -> None:
    req = PlanRequest.model_validate(load("plan_request"))
    assert req.input_type == "text"
    assert req.now.utcoffset() == timedelta(hours=5, minutes=30)


def test_journey_with_last_mile_parses() -> None:
    j = Journey.model_validate(load("journey_with_last_mile"))
    assert j.last_mile is not None and j.last_mile.is_estimate is True
    assert j.variants == ["walk_last_mile", "auto_last_mile"]


# ----------------------------------------------------------------- weights


def test_weights_exact_sum_ok() -> None:
    w = Weights(time=0.2, cost=0.25, safety=0.1, crowd=0.15, walk=0.2, on_time=0.1)
    assert sum(w.as_dict().values()) == pytest.approx(1.0)


def test_weights_within_tolerance_are_normalised() -> None:
    w = Weights(time=0.2, cost=0.25, safety=0.1, crowd=0.15, walk=0.2, on_time=0.1 + 5e-7)
    assert sum(w.as_dict().values()) == pytest.approx(1.0, abs=1e-12)


def test_weights_outside_tolerance_rejected() -> None:
    with pytest.raises(ValidationError, match="sum to 1"):
        Weights(time=0.5, cost=0.5, safety=0.1, crowd=0.0, walk=0.0, on_time=0.0)


def test_weights_need_exactly_six_keys() -> None:
    with pytest.raises(ValidationError):
        Weights.model_validate({"time": 0.5, "cost": 0.5})
    with pytest.raises(ValidationError):
        Weights.model_validate(
            {
                "time": 0.2,
                "cost": 0.25,
                "safety": 0.1,
                "crowd": 0.15,
                "walk": 0.2,
                "on_time": 0.1,
                "comfort": 0.0,
            }
        )


# ----------------------------------------------------------------- time


def test_times_are_normalised_to_ist() -> None:
    data = load("parsed_request")
    data["depart_after"] = "2026-11-10T02:10:00Z"  # same instant as 07:40 IST
    parsed = ParsedRequest.model_validate(data)
    assert parsed.depart_after.utcoffset() == timedelta(hours=5, minutes=30)
    assert parsed.depart_after.isoformat() == "2026-11-10T07:40:00+05:30"


def test_naive_time_rejected() -> None:
    data = load("parsed_request")
    data["depart_after"] = "2026-11-10T07:40:00"
    with pytest.raises(ValidationError):
        ParsedRequest.model_validate(data)


def test_ist_constant_matches_offset() -> None:
    assert datetime(2026, 1, 1, tzinfo=IST).utcoffset() == timedelta(hours=5, minutes=30)
    assert datetime(2026, 1, 1, tzinfo=UTC).astimezone(IST).hour == 5


# ----------------------------------------------------------------- IDs and city


@pytest.mark.parametrize(
    ("value", "city"),
    [("PUN:S_2231", City.pune), ("MUM:125", City.mumbai), ("NSK:T_1", City.nashik)],
)
def test_city_from_prefixed_id(value: str, city: City) -> None:
    assert city_from_id(value) is city


@pytest.mark.parametrize("value", ["S_2231", "DEL:S_1", "PUN:", "pun:S_1"])
def test_bad_prefix_rejected(value: str) -> None:
    with pytest.raises(ValueError):
        city_from_id(value)


def test_journey_city_derived_from_ids() -> None:
    data = load("journey")
    del data["city"]
    assert Journey.model_validate(data).city == City.pune.value


def test_journey_city_mismatch_rejected() -> None:
    data = load("journey")
    data["city"] = "mumbai"
    with pytest.raises(ValidationError, match="does not match ID prefix"):
        Journey.model_validate(data)


def test_road_only_journey_requires_city() -> None:
    leg = {
        "leg_id": "l1",
        "mode": "cab",
        "from": {"name": "A", "lat": 18.59, "lon": 73.73},
        "to": {"name": "B", "lat": 18.52, "lon": 73.85},
        "depart": "2026-11-10T08:00:00+05:30",
        "arrive": "2026-11-10T08:40:00+05:30",
        "distance_m": 18000,
    }
    base = {"journey_id": "j_cab", "legs": [leg], "transfers": 0, "scheduled_total_min": 40}
    with pytest.raises(ValidationError, match="city is required"):
        Journey.model_validate(base)
    assert Journey.model_validate({**base, "city": "pune"}).city == "pune"


# ----------------------------------------------------------------- next_departures (additive)


def test_next_departures_are_optional() -> None:
    data = load("journey")
    del data["next_departures"]
    assert Journey.model_validate(data).next_departures == []


def test_next_departures_must_be_later_than_the_boarding_and_in_order() -> None:
    data = load("journey")
    data["next_departures"][0]["depart"] = "2026-11-10T08:10:00+05:30"  # same as the journey's bus
    with pytest.raises(ValidationError, match="later than the journey"):
        Journey.model_validate(data)
    data = load("journey")
    data["next_departures"].reverse()
    with pytest.raises(ValidationError, match="in order"):
        Journey.model_validate(data)


def test_next_departure_trip_must_be_in_the_journeys_city() -> None:
    data = load("journey")
    data["next_departures"][0]["trip_id"] = "MUM:125_0819_01"
    with pytest.raises(ValidationError, match="mix cities"):
        Journey.model_validate(data)


def test_next_departure_cannot_arrive_before_it_departs() -> None:
    data = load("journey")
    data["next_departures"][0]["arrive"] = "2026-11-10T08:00:00+05:30"
    with pytest.raises(ValidationError, match="arrive is before depart"):
        Journey.model_validate(data)


def test_street_journey_cannot_have_next_departures() -> None:
    leg = {
        "leg_id": "l1",
        "mode": "cab",
        "from": {"name": "A", "lat": 18.59, "lon": 73.73},
        "to": {"name": "B", "lat": 18.52, "lon": 73.85},
        "depart": "2026-11-10T08:00:00+05:30",
        "arrive": "2026-11-10T08:40:00+05:30",
        "distance_m": 18000,
    }
    nd = {"trip_id": "PUN:T1", "depart": "2026-11-10T08:10:00+05:30",
          "arrive": "2026-11-10T08:50:00+05:30"}  # fmt: skip
    data = {"journey_id": "j", "city": "pune", "legs": [leg], "transfers": 0,
            "scheduled_total_min": 40, "next_departures": [nd]}  # fmt: skip
    with pytest.raises(ValidationError, match="needs a transit leg"):
        Journey.model_validate(data)


# ----------------------------------------------------------------- legs


def test_leg_from_alias_roundtrips() -> None:
    leg = Leg.model_validate(load("journey")["legs"][1])
    dumped = leg.model_dump(mode="json", by_alias=True)
    assert "from" in dumped and "from_" not in dumped
    assert dumped["from"]["stop_id"] == "PUN:S_2231"


def test_transit_leg_needs_route_id() -> None:
    leg = load("journey")["legs"][1]
    del leg["route_id"]
    with pytest.raises(ValidationError, match="route_id"):
        Leg.model_validate(leg)


def test_legs_must_be_in_time_order() -> None:
    data = load("journey")
    data["legs"][1]["depart"] = "2026-11-10T08:04:00+05:30"  # before leg 1 arrives
    with pytest.raises(ValidationError, match="departs before"):
        Journey.model_validate(data)


def test_endpoint_needs_stop_or_point() -> None:
    leg = load("journey")["legs"][0]
    leg["from"] = {"name": "Origin"}
    with pytest.raises(ValidationError, match="stop_id or both lat and lon"):
        Leg.model_validate(leg)


# ----------------------------------------------------------------- scoring and response


def test_p90_below_p50_rejected() -> None:
    data = load("scored_journey")
    data["metrics"]["time_min_p90"] = 40
    with pytest.raises(ValidationError, match="p90"):
        ScoredJourney.model_validate(data)


def test_unknown_model_version_key_rejected() -> None:
    data = load("scored_journey")
    data["model_versions"]["weather"] = "x"
    with pytest.raises(ValidationError):
        ScoredJourney.model_validate(data)


def test_clarify_needs_question() -> None:
    data = load("final_response")
    data.update(status="clarify", recommendations=[], removed=[], next_bus_advice=None, what_if=[])
    with pytest.raises(ValidationError, match="clarification_question"):
        FinalResponse.model_validate(data)
    data["clarification_question"] = "Where are you starting from?"
    assert FinalResponse.model_validate(data).status == "clarify"


def test_ranks_must_be_consecutive() -> None:
    data = load("final_response")
    data["recommendations"][0]["rank"] = 2
    with pytest.raises(ValidationError, match="ranks 1..n"):
        FinalResponse.model_validate(data)


def test_parsed_request_without_places_needs_clarification() -> None:
    data = load("parsed_request")
    data["origin"] = None
    with pytest.raises(ValidationError, match="origin and destination"):
        ParsedRequest.model_validate(data)
    data.update(needs_clarification=True, clarification_question="Where from?")
    assert ParsedRequest.model_validate(data).needs_clarification is True


def test_unknown_field_rejected() -> None:
    data = load("parsed_request")
    data["budget"] = 100
    with pytest.raises(ValidationError):
        ParsedRequest.model_validate(data)
