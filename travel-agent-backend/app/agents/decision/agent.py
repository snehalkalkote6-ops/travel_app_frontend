"""Agent 7, Decision and explanation (Backend Guide section 9; Document 2).

    run(scored_journeys, journeys, parsed_request) -> DecisionResult

1. filter.py   remove journeys that break the user's limits (reason codes in `removed`)
2. pareto.py   drop journeys another one beats on every criterion (logged, not in `removed`)
3-5. ranker.py normalise, score with the user's weights, rank, then one /predict/rank call
               (the stub keeps the order)
6. ranker.py   reason codes per journey (cheapest, fastest, low_walk, ...)
7. explain.py  facts in code -> template text in en / hi / mr. The LLM's wording of the same
               facts (explain.word, async) is added afterwards by the orchestrator's explain
               node, outside this synchronous run and its 300 ms budget
8. nothing passes: the CLOSEST_OPTIONS journeys with the smallest total violation are returned,
   closest first, and the failed limit is named ("Cheapest route is Rs 120, over your Rs 100
   limit"); they are flagged with nothing_passed and left out of `removed`.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field

from app.agents.decision import explain, pareto, ranker
from app.agents.decision import filter as limits
from app.agents.decision.candidate import Candidate
from app.agents.decision.explain import Fact
from app.agents.decision.filter import Violation
from app.clients.model_client import ModelClient
from app.core.config import Settings, get_settings
from app.schemas.journey import Journey
from app.schemas.request import ParsedRequest
from app.schemas.response import RemovedJourney
from app.schemas.scoring import ScoredJourney

log = logging.getLogger(__name__)

CLOSEST_OPTIONS = 3


@dataclass(frozen=True)
class RankedItem:
    rank: int
    journey_id: str
    score: float
    reasons: list[str]


@dataclass
class DecisionResult:
    ranked: list[RankedItem]
    removed: list[RemovedJourney]
    explanation_text: str
    language: str
    facts: list[Fact] = field(default_factory=list)
    nothing_passed: bool = False
    notice: str | None = None  # the named failed limit when nothing passed
    rank_model_version: str | None = None
    pareto_dropped: list[tuple[str, str]] = field(default_factory=list)  # (dropped, by)
    explanation_source: explain.Source = "template"  # "llm" once explain.word() was used


def _candidates(scored: Sequence[ScoredJourney], journeys: Sequence[Journey]) -> list[Candidate]:
    by_id = {j.journey_id: j for j in journeys}
    out = []
    for s in scored:
        journey = by_id.get(s.journey_id)
        if journey is None:
            log.warning("decision: no journey for scored %s; skipped", s.journey_id)
            continue
        out.append(Candidate(journey, s))
    return out


def impossible_limits(failed: Sequence[tuple[Candidate, list[Violation]]]) -> list[Violation]:
    """Per limit broken by EVERY journey: the violation of the journey that comes closest.

    That is the best any route can do for that limit: the cheapest cost, the earliest arrival,
    the least walking or the highest on-time chance.
    """
    out: list[Violation] = []
    for reason in limits.REASONS:
        per_journey = [
            next((v for v in broken if v.reason == reason), None) for _, broken in failed
        ]
        if not per_journey or any(v is None for v in per_journey):
            continue  # some journey meets this limit: it is not impossible on its own
        found = [v for v in per_journey if v is not None]
        if reason == "low_on_time_prob":
            out.append(max(found, key=lambda v: v.value))
        else:
            out.append(min(found, key=lambda v: v.value))
    return out


def run(
    scored_journeys: Sequence[ScoredJourney],
    journeys: Sequence[Journey],
    parsed_request: ParsedRequest,
    *,
    models: ModelClient | None = None,
    user_id: str | None = None,
    settings: Settings | None = None,
) -> DecisionResult:
    lang = str(parsed_request.language)
    constraints = parsed_request.constraints
    candidates = _candidates(scored_journeys, journeys)
    if not candidates:
        text, facts = explain.explain_empty(lang)
        return DecisionResult([], [], text, lang, facts)

    checked = limits.apply(candidates, constraints)
    if checked.passed:
        kept, dropped = pareto.front(checked.passed)
        own = models is None
        client = models or ModelClient(settings=settings or get_settings())
        try:
            ordered, version = ranker.rerank(
                ranker.score_all(kept, parsed_request.weights),
                client,
                user_id,
                parsed_request.depart_after,
            )
        finally:
            if own:
                client.close()
        text, facts = explain.explain_ranked(
            ordered[0].candidate, checked.failed, constraints.arrive_by, lang
        )
        result = DecisionResult(
            ranked=[],
            removed=[RemovedJourney(journey_id=i, reason=r) for i, r in checked.removed],
            explanation_text=text,
            language=lang,
            facts=facts,
            rank_model_version=version,
            pareto_dropped=dropped,
        )
    else:
        nearest = sorted(
            checked.failed,
            key=lambda cv: (limits.total_excess(cv[1]), cv[0].m.time_min_p50, cv[0].id),
        )[:CLOSEST_OPTIONS]
        closeness = {c.id: n for n, (c, _) in enumerate(nearest)}
        scored_near = ranker.score_all([c for c, _ in nearest], parsed_request.weights)
        ordered = sorted(scored_near, key=lambda s: closeness[s.candidate.id])  # closest first
        impossible = impossible_limits(checked.failed)
        closest, closest_broken = nearest[0]
        text, facts, notice = explain.explain_nothing(closest, closest_broken, impossible, lang)
        result = DecisionResult(
            ranked=[],
            removed=[
                RemovedJourney(journey_id=i, reason=r)
                for i, r in checked.removed
                if i not in closeness
            ],
            explanation_text=text,
            language=lang,
            facts=facts,
            nothing_passed=True,
            notice=notice,
        )

    codes = ranker.reasons(ordered, has_deadline=constraints.arrive_by is not None)
    result.ranked = [
        RankedItem(n, s.candidate.id, min(1.0, max(0.0, s.score)), codes[s.candidate.id])
        for n, s in enumerate(ordered, start=1)
    ]
    log.info(
        "decision candidates=%d removed=%d pareto=%d ranked=%d nothing_passed=%s",
        len(candidates),
        len(result.removed),
        len(result.pareto_dropped),
        len(result.ranked),
        result.nothing_passed,
    )
    return result
