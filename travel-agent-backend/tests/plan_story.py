"""The worked example of Backend Guide section 15 as fixed OTP answers, for the /v1/plan tests.

"Rs 100, college by 9 AM, don't walk much": at 08:05 on Tue 2026-11-10 the user is at Hinjewadi
Phase 1 and must reach COEP by 09:00. From the form (open item O1): max_cost_inr 100, arrive_by
09:00, max_walk_m 500, and slider weights that favour little walking (Document 2's example).

OTP answers (FakeOtp; everything else comes from the stubs, so the numbers are fixed):
    BUS     walk 350 m, Bus 125 08:10-08:40, walk 120 m (Rs 30 by the fare stub); the 08:30 bus
            on the same legs becomes its next departure
    SUBWAY  walk 300 m, Metro L3 08:12-08:32 to Swargate (24 km, Rs 35 cap), walk 3.5 km to COEP
            -> over the 500 m limit, so Last-mile adds "Metro + auto": a 5.03 km auto ride
            (Rs 25 + 17/km after 1.5 km = Rs 85), Rs 120 in total -> over_budget
    CAR     from the origin: the direct cab and auto, 18 km (Rs 290+) -> over_budget
            from anywhere else (the auto last mile): the 5.03 km ride above
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from app.clients.model_client import ModelClient
from app.core.config import MODEL_NAMES, Settings
from tests.otp_fakes import FakeOtp, itinerary, otp_leg, place, plan_body, query_kind

DAY = "2026-11-10"
NOW = f"{DAY}T08:05:00+05:30"
ORIGIN = place("Origin", 18.5913, 73.7389)
COEP = place("Destination", 18.5293, 73.8568)
BUS_STOP = place("Hinjewadi Phase 1 Chowk", 18.592, 73.741, "PUN:S_2231")
COEP_GATE = place("COEP Gate", 18.53, 73.8558, "PUN:S_3302")
METRO_HNJ = place("Hinjewadi Metro", 18.590, 73.742, "PUN:M_HNJ")
METRO_SWG = place("Swargate Metro", 18.5018, 73.8636, "PUN:M_SWG")
AUTO_RIDE_M = 5030.0
SLIDERS = {"time": 0.20, "cost": 0.25, "safety": 0.10, "crowd": 0.15, "walk": 0.20,
           "on_time": 0.10}  # fmt: skip


def at(hm: str) -> str:
    return f"{DAY}T{hm}:00+05:30"


def bus_125(depart: str, arrive: str) -> dict[str, Any]:
    end_walk = f"{arrive[:3]}{int(arrive[3:]) + 2:02d}"
    stops = ("PUN:S_2001", "PUN:S_2231", "PUN:S_2500", "PUN:S_3302", "PUN:S_3400")
    return itinerary(
        otp_leg("WALK", at("08:05"), at(depart), ORIGIN, BUS_STOP, distance=350.0),
        otp_leg("BUS", at(depart), at(arrive), BUS_STOP, COEP_GATE, distance=15200.0,
                route="PUN:125", trip=f"PUN:125_{depart.replace(':', '')}_01", trip_stops=stops),
        otp_leg("WALK", at(arrive), at(end_walk), COEP_GATE, COEP, distance=120.0),
    )  # fmt: skip


METRO = itinerary(
    otp_leg("WALK", at("08:06"), at("08:10"), ORIGIN, METRO_HNJ, distance=300.0),
    otp_leg("SUBWAY", at("08:12"), at("08:32"), METRO_HNJ, METRO_SWG, distance=24000.0,
            route="PUN:L3", trip="PUN:L3_0812", trip_stops=("PUN:M_HNJ", "PUN:M_SWG")),
    otp_leg("WALK", at("08:32"), at("09:16"), METRO_SWG, COEP, distance=3500.0),
)  # fmt: skip
DIRECT_CAR = itinerary(otp_leg("CAR", at("08:05"), at("08:45"), ORIGIN, COEP, distance=18000.0))
AUTO_LAST_MILE = itinerary(
    otp_leg("CAR", at("08:32"), at("08:44"), METRO_SWG, COEP, distance=AUTO_RIDE_M)
)


class StoryOtp(FakeOtp):
    """FakeOtp whose CAR answer depends on where the ride starts (direct trip or last mile)."""

    def __init__(self, *, down: bool = False) -> None:
        super().__init__(
            {
                "BUS": plan_body([bus_125("08:10", "08:40"), bus_125("08:30", "09:00")]),
                "SUBWAY+TRAM+MONORAIL": plan_body([METRO]),
            },
            down=down,
        )

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if not self.down and request.method == "POST":
            variables = json.loads(request.content)["variables"]
            if query_kind(variables) == "CAR":
                self.calls.append(variables)
                lat = variables["origin"]["location"]["coordinate"]["latitude"]
                direct = abs(lat - ORIGIN["lat"]) < 1e-6
                return httpx.Response(
                    200, json=plan_body([DIRECT_CAR if direct else AUTO_LAST_MILE])
                )
        return super().__call__(request)


def stub_models() -> ModelClient:
    return ModelClient(
        settings=Settings(),
        use_stub=dict.fromkeys(MODEL_NAMES, True),
        transport=httpx.MockTransport(lambda r: httpx.Response(503)),  # no real TLS setup
    )


def plan_body_json(request_id: str, **overrides: Any) -> dict[str, Any]:
    """POST /v1/plan body: the form request of the story."""
    body: dict[str, Any] = {
        "request_id": request_id,
        "input_type": "form",
        "language_hint": "en",
        "user_location": {"lat": 18.5913, "lon": 73.7389},
        "now": NOW,
        "ui_overrides": {"weights": SLIDERS, "night_mode": False},
        "form": {
            "origin": {"name": "Hinjewadi Phase 1", "lat": 18.5913, "lon": 73.7389},
            "destination": {"name": "COEP", "lat": 18.5293, "lon": 73.8568},
            "depart_after": NOW,
            "constraints": {
                "max_cost_inr": 100,
                "arrive_by": at("09:00"),
                "max_walk_m": 500,
                "modes_allowed": ["bus", "metro", "train", "auto", "cab"],
            },
        },
    }
    body.update(overrides)
    return body
