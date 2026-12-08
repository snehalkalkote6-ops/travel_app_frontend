"""The demo ticket in plain code (Backend Guide section 9, Agent 8; Document 2 Agent 8).

    booking_id    "b_" + 16 random hex characters
    qr_payload    "TKT|<booking_id>|<journey_id>"
    valid_from    the journey's first departure minus VALID_BEFORE (10 min): the user can show the
                  ticket while walking to the stop
    valid_to      the journey's last arrival plus VALID_AFTER (60 min): delays do not void it
    total_cost    per-person fares x passengers, but an auto or cab is paid per vehicle:
                  1-3 people share one auto, 1-4 one cab (more people take a second vehicle)
    status        stored "confirmed"; read back as "completed" once valid_to has passed

No payment code: the price is shown, never charged.
"""

from __future__ import annotations

import math
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.schemas.common import ROAD_MODES, TRANSIT_MODES, Language
from app.schemas.journey import Journey, MileLeg
from app.schemas.response import BookingStatus, Ticket
from app.utils.i18n import mode_name

VALID_BEFORE = timedelta(minutes=10)
VALID_AFTER = timedelta(minutes=60)
SEATS = {"auto": 3, "cab": 4}  # passengers per vehicle


def new_booking_id() -> str:
    return f"b_{secrets.token_hex(8)}"


def qr_payload(booking_id: str, journey_id: str) -> str:
    if "|" in booking_id or "|" in journey_id:
        raise ValueError("IDs in the QR payload must not contain '|'")
    return f"TKT|{booking_id}|{journey_id}"


def departure(journey: Journey) -> datetime:
    return journey.legs[0].depart


def arrival(journey: Journey) -> datetime:
    return journey.legs[-1].arrive


def make_ticket(booking_id: str, journey: Journey) -> Ticket:
    return Ticket(
        qr_payload=qr_payload(booking_id, journey.journey_id),
        valid_from=departure(journey) - VALID_BEFORE,
        valid_to=arrival(journey) + VALID_AFTER,
    )


def vehicles(passengers: int, mode: str) -> int:
    return math.ceil(passengers / SEATS.get(mode, 1))


@dataclass(frozen=True)
class Cost:
    total_inr: float
    per_person_inr: float  # fares every passenger pays (bus, metro, train)
    per_vehicle_inr: float  # auto and cab fares, paid once per vehicle


def booking_cost(journey: Journey, one_person_inr: float, passengers: int) -> Cost:
    """The whole party's cost from one person's total (metrics.total_cost_inr).

    One person's total = transit fares + first / last-mile auto or cab fares. A journey with no
    transit leg (a direct auto or cab) is all vehicle fare.
    """
    has_transit = any(str(leg.mode) in TRANSIT_MODES for leg in journey.legs)
    if not has_transit:
        road = next((str(leg.mode) for leg in journey.legs if str(leg.mode) in ROAD_MODES), None)
        if road is None:  # walking only
            return Cost(0.0, 0.0, 0.0)
        total = one_person_inr * vehicles(passengers, road)
        return Cost(round(total, 2), 0.0, one_person_inr)
    miles: list[MileLeg] = [m for m in (journey.first_mile, journey.last_mile) if m is not None]
    road_legs = [m for m in miles if str(m.mode) in ROAD_MODES]
    vehicle_part = sum(m.cost_inr for m in road_legs)
    per_person = max(0.0, one_person_inr - vehicle_part)
    total = per_person * passengers + sum(
        m.cost_inr * vehicles(passengers, str(m.mode)) for m in road_legs
    )
    return Cost(round(total, 2), per_person, vehicle_part)


def status_at(stored: str, valid_to: datetime, now: datetime) -> BookingStatus:
    """A confirmed ticket whose validity has ended is shown as completed."""
    if stored == "confirmed" and now > valid_to:
        return "completed"
    if stored in ("confirmed", "cancelled", "expired", "completed"):
        return stored  # type: ignore[return-value]
    return "confirmed"


def _distance(metres: int) -> str:
    return f"{metres} m" if metres < 1000 else f"{metres / 1000:.1f} km"


def route_summary(journey: Journey, lang: Language | str = "en") -> str:
    """'Walk 350 m > Bus 125 > Walk 120 m' (trip history line)."""
    parts: list[str] = []
    for leg in journey.legs:
        mode = str(leg.mode)
        name = mode_name(lang, mode)
        name = name[:1].upper() + name[1:]
        if mode in TRANSIT_MODES:
            route = leg.route_short_name or (leg.route_id or "").split(":")[-1]
            parts.append(f"{name} {route}".strip())
        else:
            parts.append(f"{name} {_distance(leg.distance_m)}")
    return " > ".join(parts)
