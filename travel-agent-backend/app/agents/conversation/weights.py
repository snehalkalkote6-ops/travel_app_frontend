"""Soft wishes -> weights (Backend Guide section 9, Agent 2 step 5). Pure code, no LLM.

Which weights the request gets:
    1. sliders (ui_overrides.weights): they win outright, the text never changes them
       ("if the user wrote text and also moved sliders, the text is parsed and the sliders win")
    2. otherwise a BASE: the user's saved weights, else the app's night profile after sunset (or
       with the night-mode switch), else the day profile (scoring.aggregate.weights_for),
       and on top of it what the user stressed in words (parser.Preferences):
           high        weight x HIGH_FACTOR,  ("safest", "cheapest", "don't want to walk much")
                       at least HIGH_MIN (a saved weight of 0 still rises)
           low         weight x LOW_FACTOR    ("cost doesn't matter", "not in a hurry")
           not_stated  unchanged              (unstated means saved preferences / defaults)
       then everything is divided by the new total, so the six weights sum to 1 again.

Example on the day profile (time .25, cost .20, safety .15, crowd .15, walk .15, on_time .10),
"safest, cost doesn't matter": safety .15 x 3 = .45, cost .20 x .2 = .04, total 1.14 ->
safety .39 (highest), cost .035 (lowest), the others shrink a little.
"""

from __future__ import annotations

from app.agents.conversation.parser import Preferences
from app.agents.scoring.aggregate import weights_for
from app.schemas.common import WEIGHT_KEYS, Weights

HIGH_FACTOR = 3.0
HIGH_MIN = 0.2
LOW_FACTOR = 0.2
FACTORS = {"high": HIGH_FACTOR, "low": LOW_FACTOR, "not_stated": 1.0}


def apply_preferences(base: Weights, preferences: Preferences) -> Weights:
    stated = preferences.stated()
    if not stated:
        return base
    raw = {k: getattr(base, k) * FACTORS[stated.get(k, "not_stated")] for k in WEIGHT_KEYS}
    for k, importance in stated.items():
        if importance == "high":
            raw[k] = max(raw[k], HIGH_MIN)
    total = sum(raw.values())
    return Weights(**{k: v / total for k, v in raw.items()})


def choose_weights(
    preferences: Preferences,
    *,
    sliders: Weights | None,
    saved: Weights | None,
    night: bool,
) -> Weights:
    if sliders is not None:
        return sliders
    return apply_preferences(weights_for(saved, night), preferences)
