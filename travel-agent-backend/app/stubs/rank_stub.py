"""Rank stub (Model 6): keeps the order it is given.

The Decision agent passes journeys already ordered by the weighted formula, so until the ranker
is trained on real route choices the stub returns that order with a descending personal_score.
"""

from __future__ import annotations

from app.stubs._base import Item, Items

MODEL_VERSION = "rank-v0.1.0-passthrough"


def predict_one(item: Item) -> Item:
    journeys = item["journeys"]
    n = max(len(journeys), 1)
    return {
        "ranked": [
            {"journey_id": j["journey_id"], "personal_score": round(1.0 - i / n, 4)}
            for i, j in enumerate(journeys)
        ],
        "model_version": MODEL_VERSION,
    }


def predict(items: Items) -> Items:
    return [predict_one(item) for item in items]
