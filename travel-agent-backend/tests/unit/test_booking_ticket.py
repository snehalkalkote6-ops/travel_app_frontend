"""Agent 8's ticket rules in plain code (app/agents/booking/ticket.py): no database."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from app.agents.booking import ticket
from app.schemas.journey import Journey

ROOT = Path(__file__).resolve().parents[2]
DETAIL = json.loads((ROOT / "tests/fixtures/api/booking_detail.json").read_text(encoding="utf-8"))
BUS_125 = Journey.model_validate(DETAIL["journey"])  # walk 08:05 > bus 125 > walk, arrive 08:50


def with_miles(
    journey: Journey, first: dict[str, Any] | None, last: dict[str, Any] | None
) -> Journey:
    data = journey.model_dump(mode="json", by_alias=True)
    data["first_mile"], data["last_mile"] = first, last
    return Journey.model_validate(data)


def road_only(mode: str) -> Journey:
    leg = {"leg_id": "l1", "mode": mode, "from": {"name": "A", "lat": 18.59, "lon": 73.74},
           "to": {"name": "B", "lat": 18.53, "lon": 73.86}, "depart": "2026-11-10T08:05:00+05:30",
           "arrive": "2026-11-10T08:45:00+05:30", "distance_m": 19000}  # fmt: skip
    return Journey.model_validate({"journey_id": f"j_{mode}", "city": "pune", "legs": [leg],
                                   "transfers": 0, "scheduled_total_min": 40})  # fmt: skip


def auto(cost: float) -> dict[str, Any]:
    return {"mode": "auto", "distance_m": 1100, "duration_min": 6, "cost_inr": cost}


def test_booking_id_and_qr_payload() -> None:
    booking_id = ticket.new_booking_id()
    assert re.fullmatch(r"b_[0-9a-f]{16}", booking_id)
    assert ticket.new_booking_id() != booking_id
    assert ticket.qr_payload("b_5531", "j_001") == "TKT|b_5531|j_001"
    with pytest.raises(ValueError):
        ticket.qr_payload("b_1", "j|001")  # would make the payload ambiguous


def test_ticket_window_10_min_before_to_60_min_after() -> None:
    t = ticket.make_ticket("b_5531", BUS_125)
    assert t.qr_payload == "TKT|b_5531|j_001"
    assert t.valid_from.isoformat() == "2026-11-10T07:55:00+05:30"  # departs 08:05
    assert t.valid_to.isoformat() == "2026-11-10T09:50:00+05:30"  # arrives 08:50


@pytest.mark.parametrize(
    ("passengers", "total", "per_person"),
    [(1, 35.0, 35.0), (2, 70.0, 35.0), (3, 105.0, 35.0)],
)
def test_transit_fares_are_per_person(passengers: int, total: float, per_person: float) -> None:
    cost = ticket.booking_cost(BUS_125, 35.0, passengers)
    assert (cost.total_inr, cost.per_person_inr, cost.per_vehicle_inr) == (total, per_person, 0.0)


@pytest.mark.parametrize(
    ("passengers", "total"),
    [(1, 60.0), (3, 25 * 3 + 35.0), (4, 25 * 4 + 70.0)],  # a 4th person needs a 2nd auto
)
def test_an_auto_last_mile_is_paid_per_vehicle(passengers: int, total: float) -> None:
    journey = with_miles(BUS_125, None, auto(35.0))  # bus Rs 25 + auto Rs 35 = Rs 60 per person
    assert ticket.booking_cost(journey, 60.0, passengers).total_inr == total


@pytest.mark.parametrize(
    ("mode", "passengers", "total"),
    [("cab", 4, 400.0), ("cab", 5, 800.0), ("auto", 3, 180.0), ("auto", 4, 360.0)],
)
def test_a_direct_cab_or_auto_is_all_vehicle_fare(mode: str, passengers: int, total: float) -> None:
    one = 400.0 if mode == "cab" else 180.0
    assert ticket.booking_cost(road_only(mode), one, passengers).total_inr == total


def test_walking_is_free_for_everyone() -> None:
    assert ticket.booking_cost(road_only("walk"), 0.0, 4).total_inr == 0.0


def test_a_confirmed_ticket_reads_as_completed_after_it_ends() -> None:
    valid_to = datetime.fromisoformat("2026-11-10T09:50:00+05:30")
    assert ticket.status_at("confirmed", valid_to, valid_to) == "confirmed"
    assert ticket.status_at("confirmed", valid_to, valid_to + timedelta(seconds=1)) == "completed"
    assert ticket.status_at("cancelled", valid_to, valid_to + timedelta(days=1)) == "cancelled"


def test_route_summary_matches_the_history_fixture() -> None:
    assert ticket.route_summary(BUS_125) == "Walk 350 m > Bus 125 > Walk 120 m"
    assert ticket.route_summary(road_only("auto")) == "Auto 19.0 km"
    assert ticket.route_summary(BUS_125, "mr") == "चालत 350 m > बस 125 > चालत 120 m"
