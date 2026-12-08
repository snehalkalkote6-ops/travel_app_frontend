"""Sanity checks on the direction of each stub rule (the numbers are heuristics; the directions
are what the agents and the explanation rely on)."""

from __future__ import annotations

from typing import Any

from app.stubs import crowd_stub, delay_stub, eta_stub, fare_stub, lastmile_stub, safety_stub
from app.stubs.delay_stub import p_on_time_from_quantiles

PEAK = "2026-11-10T08:45:00+05:30"
OFFPEAK = "2026-11-10T13:30:00+05:30"
NIGHT = "2026-11-11T00:30:00+05:30"
NO_RAIN = {"rain_mm": 0.0, "temp_c": 27}
RAIN = {"rain_mm": 4.0, "temp_c": 24}


def crowd_item(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "city": "pune",
        "route_id": "PUN:125",
        "trip_id": "PUN:125_0845_01",
        "stop_id": "PUN:S_2231",
        "stop_sequence": 12,
        "stops_total": 30,
        "departure_time": PEAK,
        "prev_bus_gap_min": 10,
        "next_bus_gap_min": 10,
        "live_delay_min": 0,
        "bus_type": "standard",
        "weather": NO_RAIN,
        "is_holiday": False,
        "event_flag": "none",
    }
    return {**base, **over}


def test_crowd_peak_is_fuller_than_off_peak_and_long_gap_fills_bus() -> None:
    peak = crowd_stub.predict_one(crowd_item())
    off = crowd_stub.predict_one(crowd_item(departure_time=OFFPEAK))
    long_gap = crowd_stub.predict_one(crowd_item(prev_bus_gap_min=20))
    assert peak["load_pct"] > off["load_pct"]
    assert long_gap["load_pct"] > peak["load_pct"]
    assert peak["seat_chance"] < off["seat_chance"]
    assert peak["crowd_level"] == "High" and off["crowd_level"] == "Low"


def test_delay_p_on_time_curve() -> None:
    assert p_on_time_from_quantiles(0, 4, 11) == 0.02
    assert p_on_time_from_quantiles(4, 4, 11) == 0.5
    assert p_on_time_from_quantiles(11, 4, 11) == 0.9
    assert p_on_time_from_quantiles(30, 4, 11) == 0.98
    assert p_on_time_from_quantiles(7.5, 4, 11) == 0.7


def test_delay_rain_and_peak_increase_delay_and_metro_is_more_punctual() -> None:
    item: dict[str, Any] = {
        "city": "pune",
        "mode": "bus",
        "route_id": "PUN:125",
        "trip_id": None,
        "from_stop_id": "PUN:S_1",
        "to_stop_id": "PUN:S_2",
        "scheduled_departure": OFFPEAK,
        "scheduled_travel_min": 38,
        "slack_min": 10,
        "weather": NO_RAIN,
        "is_holiday": False,
    }
    dry = delay_stub.predict_one(item)
    wet = delay_stub.predict_one({**item, "weather": RAIN})
    peak = delay_stub.predict_one({**item, "scheduled_departure": PEAK})
    metro = delay_stub.predict_one({**item, "mode": "metro"})
    assert wet["delay_p50_min"] > dry["delay_p50_min"]
    assert peak["delay_p90_min"] > dry["delay_p90_min"]
    assert metro["delay_p50_min"] < dry["delay_p50_min"]
    assert wet["p_on_time"] < dry["p_on_time"]
    for out in (dry, wet, peak, metro):
        assert out["delay_p90_min"] >= out["delay_p50_min"]


def test_eta_passthrough_with_peak_multiplier_and_distance_fallback() -> None:
    item: dict[str, Any] = {
        "city": "pune",
        "vehicle": "auto",
        "origin": {"lat": 18.59, "lon": 73.73},
        "destination": {"lat": 18.50, "lon": 73.86},
        "departure_time": OFFPEAK,
        "distance_km": 17.4,
        "api_eta_min": 40,
        "weather": NO_RAIN,
        "is_holiday": False,
    }
    off = eta_stub.predict_one(item)
    peak = eta_stub.predict_one({**item, "departure_time": PEAK})
    no_api = eta_stub.predict_one({**item, "api_eta_min": None})
    assert off["eta_p50_min"] == 40.0
    assert peak["eta_p50_min"] == 50.0
    assert no_api["eta_p50_min"] > 0
    assert peak["eta_p90_min"] > peak["eta_p50_min"]


def test_safety_lower_at_night_and_factors_returned() -> None:
    day = safety_stub.predict_one(
        {
            "city": "pune",
            "entity_type": "stop",
            "entity_id": "PUN:S_1",
            "polyline": None,
            "time": OFFPEAK,
        }
    )
    night = safety_stub.predict_one(
        {
            "city": "pune",
            "entity_type": "stop",
            "entity_id": "PUN:S_1",
            "polyline": None,
            "time": NIGHT,
        }
    )
    assert night["safety_score"] < day["safety_score"]
    assert set(night["factors"]) == {"lighting", "activity", "police_distance", "user_reports"}


def test_lastmile_rain_and_far_stand_raise_wait_and_lower_availability() -> None:
    item: dict[str, Any] = {
        "city": "pune",
        "point": {"lat": 18.529, "lon": 73.874},
        "mode": "auto",
        "time": OFFPEAK,
        "nearest_auto_stand_m": 100,
        "weather": NO_RAIN,
        "is_holiday": False,
    }
    near = lastmile_stub.predict_one(item)
    far = lastmile_stub.predict_one({**item, "nearest_auto_stand_m": 1200})
    wet = lastmile_stub.predict_one({**item, "weather": RAIN})
    assert far["wait_p50_min"] > near["wait_p50_min"]
    assert wet["availability_prob"] < near["availability_prob"]
    assert near["wait_p90_min"] > near["wait_p50_min"]


def test_fare_rules() -> None:
    bus = fare_stub.predict_one(
        {
            "city": "pune",
            "mode": "bus",
            "distance_km": 15.2,
            "time": PEAK,
            "from_stop_id": "PUN:S_1",
            "to_stop_id": "PUN:S_2",
            "wait_min": None,
        }
    )
    auto_day = fare_stub.predict_one(
        {
            "city": "pune",
            "mode": "auto",
            "distance_km": 1.1,
            "time": PEAK,
            "from_stop_id": None,
            "to_stop_id": None,
            "wait_min": 6,
        }
    )
    auto_night = fare_stub.predict_one(
        {
            **{
                "city": "pune",
                "mode": "auto",
                "distance_km": 1.1,
                "from_stop_id": None,
                "to_stop_id": None,
                "wait_min": 6,
            },
            "time": NIGHT,
        }
    )
    assert bus["is_estimate"] is False and bus["fare_inr"] == 30.0
    assert auto_day["fare_inr"] == 25.0 and auto_day["is_estimate"] is True  # minimum fare
    assert auto_night["breakdown"]["night_surcharge"] > 0
    assert auto_night["fare_inr"] > auto_day["fare_inr"]
    assert bus["fare_inr"] == bus["breakdown"]["base"] + bus["breakdown"]["distance"]
