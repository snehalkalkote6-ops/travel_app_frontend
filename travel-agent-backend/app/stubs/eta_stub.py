"""ETA stub (Model 3): pass the traffic API's estimate through with a fixed peak-hour multiplier.

Without api_eta_min (traffic API down) the time comes from distance at a city average speed.
"""

from __future__ import annotations

from app.stubs._base import Item, Items, hour_of, is_night, is_peak, is_shoulder, r1, rain_mm

MODEL_VERSION = "eta-v0.1.0-passthrough"
PEAK_FACTOR = 1.25
SHOULDER_FACTOR = 1.10
NIGHT_FACTOR = 0.85
RAIN_FACTOR = 1.15
P90_OVER_P50 = 1.35
FALLBACK_SPEED_KMPH = {"auto": 18.0, "cab": 22.0}


def predict_one(item: Item) -> Item:
    hour = hour_of(item["departure_time"])
    api_eta = item.get("api_eta_min")
    if api_eta is None:
        speed = FALLBACK_SPEED_KMPH.get(item["vehicle"], 20.0)
        base = float(item["distance_km"]) / speed * 60.0 + 3.0  # +3 min for pickup and stops
    else:
        base = float(api_eta)

    factor = (
        PEAK_FACTOR
        if is_peak(hour)
        else SHOULDER_FACTOR
        if is_shoulder(hour)
        else NIGHT_FACTOR
        if is_night(hour)
        else 1.0
    )
    if rain_mm(item) > 0:
        factor *= RAIN_FACTOR
    if item.get("is_holiday"):
        factor *= 0.9

    p50 = base * factor
    return {
        "eta_p50_min": r1(p50),
        "eta_p90_min": r1(p50 * P90_OVER_P50),
        "model_version": MODEL_VERSION,
    }


def predict(items: Items) -> Items:
    return [predict_one(item) for item in items]
