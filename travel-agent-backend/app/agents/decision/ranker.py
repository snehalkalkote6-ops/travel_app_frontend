"""Steps 3-6: normalise, score, rank, ask the rank model, reason codes (Backend Guide 9, Agent 7).

Normalise (min-max over the journeys still in the running)
    norm(x) = (x - min) / (max - min); if every value is the same, norm = 0 for all.
    Applied to time_min_p50, total_cost_inr and walk_m, which have no natural scale. crowd_score,
    safety_score and p_on_time are already 0..1 and enter the formula as they are.

Score (weights from the request, six keys summing to 1, so the score is 0..1)
    score = w_time    * (1 - time_norm)
          + w_cost    * (1 - cost_norm)
          + w_safety  * safety_score
          + w_crowd   * (1 - crowd_score)
          + w_walk    * (1 - walk_norm)
          + w_on_time * p_on_time
    "1 - norm" turns "less is better" into "more is better": the fastest journey gets the full
    time weight, the slowest none of it.

Rank: highest score first; ties go to the faster, then the cheaper journey, then the id.
A journey with an unknown cost (a paid leg without any price) gets no cost credit (cost_norm 1,
as the most expensive of the list) and is ranked after every journey with a known cost, whatever
its score; it is never "cheapest".
Then the rank model (/predict/rank, one call) may reorder for the user; the stub keeps the order.

Reasons (codes the app turns into chips), compared within the ranked list:
    cheapest, fastest, safest, least_crowded   best value of the list (and not all equal)
    low_walk        within LOW_WALK_SLACK_M (100 m) of the least walking (and not all equal)
    step_free       every walk is known to be step-free
    NNpct_on_time   the on-time chance in percent, only when the user gave a deadline
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime

from app.agents.decision.candidate import Candidate
from app.clients.model_client import ModelClient
from app.schemas.common import IST, Weights
from app.schemas.scoring import Metrics

log = logging.getLogger(__name__)

LOW_WALK_SLACK_M = 100


@dataclass(frozen=True)
class Scored:
    candidate: Candidate
    score: float
    norms: dict[str, float]  # time, cost, walk after normalisation (for the explanation)


def normalise(values: Sequence[float]) -> list[float]:
    """Min-max to 0..1; all equal (or a single value) gives 0 everywhere."""
    if not values:
        return []
    lo, hi = min(values), max(values)
    if hi == lo:
        return [0.0 for _ in values]
    return [(v - lo) / (hi - lo) for v in values]


def score_one(
    m: Metrics, time_norm: float, cost_norm: float, walk_norm: float, w: Weights
) -> float:
    return (
        w.time * (1 - time_norm)
        + w.cost * (1 - cost_norm)
        + w.safety * m.safety_score
        + w.crowd * (1 - m.crowd_score)
        + w.walk * (1 - walk_norm)
        + w.on_time * m.p_on_time
    )


def score_all(candidates: Sequence[Candidate], weights: Weights) -> list[Scored]:
    """Score every candidate against the others, best first."""
    times = normalise([c.m.time_min_p50 for c in candidates])
    costs = _cost_norms(candidates)
    walks = normalise([float(c.m.walk_m) for c in candidates])
    scored = [
        Scored(
            c,
            round(score_one(c.m, t, k, w, weights), 4),
            {"time": round(t, 4), "cost": round(k, 4), "walk": round(w, 4)},
        )
        for c, t, k, w in zip(candidates, times, costs, walks, strict=True)
    ]
    return sorted(
        scored,
        key=lambda s: (
            not s.candidate.cost_known,  # known costs first
            -s.score,
            s.candidate.m.time_min_p50,
            s.candidate.m.total_cost_inr,
            s.candidate.id,
        ),
    )


def _cost_norms(candidates: Sequence[Candidate]) -> list[float]:
    """Cost normalised over the journeys whose cost is known; the others get 1 (no credit)."""
    known = [c.m.total_cost_inr for c in candidates if c.cost_known]
    norms = iter(normalise(known))
    return [next(norms) if c.cost_known else 1.0 for c in candidates]


def rerank(
    ordered: Sequence[Scored], models: ModelClient, user_id: str | None, when: datetime
) -> tuple[list[Scored], str | None]:
    """One /predict/rank call; the model's order wins if it returns the same journeys."""
    if not ordered:
        return [], None
    local = when.astimezone(IST)
    item = {
        "user_id": user_id,
        "journeys": [
            {
                "journey_id": s.candidate.id,
                "time_min": s.candidate.m.time_min_p50,
                "cost_inr": s.candidate.m.total_cost_inr,
                "crowd_score": s.candidate.m.crowd_score,
                "safety_score": s.candidate.m.safety_score,
                "walk_m": s.candidate.m.walk_m,
                "p_on_time": s.candidate.m.p_on_time,
            }
            for s in ordered
        ],
        "context": {"hour": local.hour, "day": local.weekday()},
    }
    try:
        result = models.predict("rank", [item])
        answer = result.items[0]
        new_order = [str(r["journey_id"]) for r in answer["ranked"]]
    except Exception as exc:  # noqa: BLE001 - the formula order is a complete answer
        log.warning("rank model unusable, keeping the formula order: %s", exc)
        return list(ordered), None
    by_id = {s.candidate.id: s for s in ordered}
    if sorted(new_order) != sorted(by_id):
        log.warning("rank model returned other journeys %s; keeping the formula order", new_order)
        return list(ordered), None
    return [by_id[i] for i in new_order], str(answer.get("model_version") or "") or None


# --------------------------------------------------------------------------- reasons


def _best(
    ranked: Sequence[Scored], get: Callable[[Metrics], float], *, higher: bool
) -> set[str] | None:
    """Ids holding the best value; None when every journey has the same value."""
    values = {s.candidate.id: get(s.candidate.m) for s in ranked}
    if len(set(values.values())) < 2:
        return None
    best = max(values.values()) if higher else min(values.values())
    return {i for i, v in values.items() if v == best}


def reasons(ranked: Sequence[Scored], *, has_deadline: bool) -> dict[str, list[str]]:
    """journey_id -> reason codes, in a fixed order."""
    priced = [s for s in ranked if s.candidate.cost_known]
    cheapest = _best(priced, lambda m: m.total_cost_inr, higher=False) or set()
    fastest = _best(ranked, lambda m: m.time_min_p50, higher=False) or set()
    safest = _best(ranked, lambda m: m.safety_score, higher=True) or set()
    calm = _best(ranked, lambda m: m.crowd_score, higher=False) or set()
    walks = [s.candidate.m.walk_m for s in ranked]
    low_walk_max = min(walks, default=0) + LOW_WALK_SLACK_M if len(set(walks)) > 1 else None

    out: dict[str, list[str]] = {}
    for s in ranked:
        m, codes = s.candidate.m, []
        if s.candidate.id in cheapest:
            codes.append("cheapest")
        if s.candidate.id in fastest:
            codes.append("fastest")
        if low_walk_max is not None and m.walk_m <= low_walk_max:
            codes.append("low_walk")
        if s.candidate.id in safest:
            codes.append("safest")
        if s.candidate.id in calm:
            codes.append("least_crowded")
        if m.accessibility.step_free and m.accessibility.is_known:
            codes.append("step_free")
        if has_deadline:
            codes.append(f"{round(m.p_on_time * 100)}pct_on_time")
        out[s.candidate.id] = codes
    return out
