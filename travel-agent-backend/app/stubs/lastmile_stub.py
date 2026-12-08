"""Last-mile stub (Model 5): wait time by hour, distance to the nearest auto stand, rain and mode.

Base wait by hour (peak and night are worst), plus one minute per 200 m beyond the first 200 m to
an auto stand, times 1.5 in rain. Availability falls with the same drivers. Cabs wait a little
longer but are a bit more reliable at night.
"""

from __future__ import annotations

from app.stubs._base import Item, Items, clip, hour_of, is_night, is_peak, r1, r2, rain_mm

MODEL_VERSION = "lastmile-v0.1.0-rules"
P90_OVER_P50 = 2.2


def predict_one(item: Item) -> Item:
    hour = hour_of(item["time"])
    mode = item["mode"]

    wait = 8.0 if is_peak(hour) else 12.0 if is_night(hour) else 5.0
    availability = 0.65 if is_night(hour) else 0.80 if is_peak(hour) else 0.90

    stand_m = item.get("nearest_auto_stand_m")
    if stand_m is None:
        wait += 3.0  # unknown stand -> assume none close by
        availability -= 0.10
    else:
        extra = clip((float(stand_m) - 200.0) / 200.0, 0.0, 8.0)
        wait += extra
        availability -= 0.03 * extra

    if rain_mm(item) > 0:
        wait *= 1.5
        availability -= 0.20
    if mode == "cab":
        wait += 2.0
        if is_night(hour):
            availability += 0.10

    return {
        "wait_p50_min": r1(wait),
        "wait_p90_min": r1(wait * P90_OVER_P50),
        "availability_prob": r2(clip(availability, 0.05, 0.98)),
        "model_version": MODEL_VERSION,
    }


def predict(items: Items) -> Items:
    return [predict_one(item) for item in items]
