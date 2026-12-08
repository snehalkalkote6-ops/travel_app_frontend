"""Delay stub (Model 2): a fixed buffer per mode and hour, scaled by rain.

p_on_time is the chance that the delay stays under slack_min. The rule uses the same piecewise
linear curve as Backend Guide section 10.3: P(delay <= p50) = 0.5 and P(delay <= p90) = 0.9,
interpolated linearly, clipped to 0.02..0.98.
"""

from __future__ import annotations

from app.stubs._base import Item, Items, clip, hour_of, is_peak, r1, r2, rain_mm

MODEL_VERSION = "delay-v0.1.0-buffer"

# (p50 share of travel time, p50 fixed minutes, p90 share, p90 fixed minutes)
BUFFER = {
    "bus": (0.08, 1.0, 0.22, 5.0),
    "metro": (0.00, 1.0, 0.02, 3.0),
    "train": (0.05, 2.0, 0.15, 8.0),
}
PEAK_EXTRA_MIN = {"bus": 3.0, "metro": 0.5, "train": 2.0}
RAIN_FACTOR = 1.3


def p_on_time_from_quantiles(slack: float, p50: float, p90: float) -> float:
    """Probability the delay is at most `slack`, from the two quantiles."""
    if slack <= 0:
        return 0.02
    if slack <= p50:
        p = 0.5 * slack / p50 if p50 > 0 else 0.5
    elif slack <= p90:
        p = 0.5 + 0.4 * (slack - p50) / max(p90 - p50, 1e-9)
    else:
        p = 0.9 + 0.08 * min(1.0, (slack - p90) / max(p90, 1.0))
    return clip(p, 0.02, 0.98)


def predict_one(item: Item) -> Item:
    mode = item["mode"]
    share50, fix50, share90, fix90 = BUFFER.get(mode, BUFFER["bus"])
    travel = float(item["scheduled_travel_min"])
    hour = hour_of(item["scheduled_departure"])

    p50 = share50 * travel + fix50
    p90 = share90 * travel + fix90
    if is_peak(hour):
        p50 += PEAK_EXTRA_MIN.get(mode, 0.0)
        p90 += 2 * PEAK_EXTRA_MIN.get(mode, 0.0)
    if rain_mm(item) > 0:
        p50 *= RAIN_FACTOR
        p90 *= RAIN_FACTOR
    if item.get("is_holiday"):
        p50 *= 0.8
        p90 *= 0.8
    p90 = max(p90, p50)

    return {
        "delay_p50_min": r1(p50),
        "delay_p90_min": r1(p90),
        "p_on_time": r2(p_on_time_from_quantiles(float(item["slack_min"]), p50, p90)),
        "model_version": MODEL_VERSION,
    }


def predict(items: Items) -> Items:
    return [predict_one(item) for item in items]
