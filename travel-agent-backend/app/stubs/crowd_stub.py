"""Crowd stub (Model 1): peak hour x gap before the bus x position along the route.

load_pct starts from a base by hour, rises with the gap since the previous bus (a long gap means
more people waiting), with rain and with an event, falls on holidays and near the route ends.
"""

from __future__ import annotations

from app.stubs._base import Item, Items, clip, hour_of, is_peak, is_shoulder, r2, rain_mm

MODEL_VERSION = "crowd-v0.1.0-rules"
CONFIDENCE = 0.5  # rules, not a trained model


def _load_pct(item: Item) -> float:
    hour = hour_of(item["departure_time"])
    load = 72.0 if is_peak(hour) else 50.0 if is_shoulder(hour) else 32.0

    gap = item.get("prev_bus_gap_min")
    if gap is not None:
        load += clip((float(gap) - 10.0) * 1.5, -12.0, 20.0)  # long gap -> fuller bus

    load += clip(float(item.get("live_delay_min") or 0.0), 0.0, 15.0) * 0.6  # a late bus fills up
    if rain_mm(item) > 0:
        load += 10.0
    if item.get("is_holiday"):
        load -= 15.0
    if (item.get("event_flag") or "none") != "none":
        load += 15.0

    position = item["stop_sequence"] / max(item["stops_total"], 1)
    if position < 0.2 or position > 0.8:  # still filling near the start, emptying near the end
        load -= 10.0
    return clip(load, 5.0, 100.0)


def predict_one(item: Item) -> Item:
    load = _load_pct(item)
    level = "Low" if load < 40 else "Medium" if load < 70 else "High"
    seat_chance = clip((85.0 - load) / 85.0, 0.02, 0.98)
    return {
        "crowd_level": level,
        "load_pct": round(load),
        "seat_chance": r2(seat_chance),
        "confidence": CONFIDENCE,
        "model_version": MODEL_VERSION,
    }


def predict(items: Items) -> Items:
    return [predict_one(item) for item in items]
