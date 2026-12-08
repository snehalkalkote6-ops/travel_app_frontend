"""Fare formula (not trained): RTO tariff cards and transit fare stages, Pune values for now.

fare = max(min_fare, base + per_km * max(0, distance_km - included_km)) + night surcharge.
Transit fares are exact (is_estimate false); auto and cab fares are estimates (surge, meter
rounding). The city table moves to the fare_rules table (dataset D4) when load_fares.py exists;
wait_min is accepted but not charged by the stub so the breakdown keeps the three agreed keys.
"""

from __future__ import annotations

from typing import NamedTuple

from app.stubs._base import Item, Items, hour_of, is_night

MODEL_VERSION = "fare-v1-rto"


class Tariff(NamedTuple):
    base_fare: float
    included_km: float
    per_km: float
    min_fare: float
    max_fare: float | None
    night_pct: float
    is_estimate: bool


# Pune, Nov 2026 approximations; Mumbai and Nashik fall back to Pune until D4 is loaded.
TARIFFS: dict[str, dict[str, Tariff]] = {
    "pune": {
        "bus": Tariff(10.0, 2.0, 1.5, 10.0, 60.0, 0.0, False),
        "metro": Tariff(10.0, 2.0, 2.5, 10.0, 35.0, 0.0, False),
        "train": Tariff(5.0, 5.0, 0.5, 5.0, 30.0, 0.0, False),
        "auto": Tariff(25.0, 1.5, 17.0, 25.0, None, 50.0, True),
        "cab": Tariff(50.0, 2.0, 15.0, 50.0, None, 25.0, True),
    }
}


def tariff_for(city: str, mode: str) -> Tariff:
    table = TARIFFS.get(city) or TARIFFS["pune"]
    return table.get(mode) or TARIFFS["pune"][mode]


def predict_one(item: Item) -> Item:
    t = tariff_for(item["city"], item["mode"])
    distance_km = float(item["distance_km"])

    distance_part = max(0.0, distance_km - t.included_km) * t.per_km
    fare = max(t.min_fare, t.base_fare + distance_part)
    if t.max_fare is not None:
        fare = min(fare, t.max_fare)
    fare = float(round(fare))  # whole rupees, as on the ticket or meter
    night = float(round(fare * t.night_pct / 100.0)) if is_night(hour_of(item["time"])) else 0.0

    return {
        "fare_inr": fare + night,
        "breakdown": {  # always sums to fare_inr
            "base": t.base_fare,
            "distance": fare - t.base_fare,
            "night_surcharge": night,
        },
        "is_estimate": t.is_estimate,
        "model_version": MODEL_VERSION,
    }


def predict(items: Items) -> Items:
    return [predict_one(item) for item in items]
