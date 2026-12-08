"""Safety stub (Model 4): weighted sum of fixed factor scores with a time-of-day multiplier.

The real model will read OSM features (lighting, shops open, police distance, footpaths). The
stub has no map yet, so it uses typical daytime factor values per entity type and lowers lighting
and activity in the evening and at night. Always an estimate; the factors are returned so the app
can show why.
"""

from __future__ import annotations

from app.stubs._base import Item, Items, clip, hour_of, is_evening, is_night, r2

MODEL_VERSION = "safety-v0.1.0-osm-weights"

# Daytime factor values. Stops are busier and better lit than an average road segment.
DAY_FACTORS = {
    "stop": {"lighting": 0.80, "activity": 0.75, "police_distance": 0.70, "user_reports": 0.70},
    "route": {"lighting": 0.70, "activity": 0.60, "police_distance": 0.65, "user_reports": 0.70},
}
WEIGHTS = {"lighting": 0.35, "activity": 0.30, "police_distance": 0.15, "user_reports": 0.20}
NIGHT_MULT = {"lighting": 0.70, "activity": 0.45}
EVENING_MULT = {"lighting": 0.90, "activity": 0.80}


def predict_one(item: Item) -> Item:
    hour = hour_of(item["time"])
    factors = dict(DAY_FACTORS.get(item["entity_type"], DAY_FACTORS["route"]))
    mult = NIGHT_MULT if is_night(hour) else EVENING_MULT if is_evening(hour) else {}
    for key, m in mult.items():
        factors[key] = clip(factors[key] * m, 0.0, 1.0)

    score = sum(WEIGHTS[k] * factors[k] for k in WEIGHTS)
    return {
        "safety_score": r2(clip(score, 0.0, 1.0)),
        "factors": {k: r2(v) for k, v in factors.items()},
        "model_version": MODEL_VERSION,
    }


def predict(items: Items) -> Items:
    return [predict_one(item) for item in items]
