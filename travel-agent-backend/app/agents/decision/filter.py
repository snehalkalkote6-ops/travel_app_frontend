"""Step 1, hard constraints (Backend Guide section 9, Agent 7).

A journey is removed when it breaks a limit the user really set (Agent 2 never invents one):

    over_budget        total_cost_inr       > max_cost_inr
    too_late           typical arrival      > arrive_by      (departure + time_min_p50)
    over_walk_limit    walk_m               > max_walk_m
    low_on_time_prob   p_on_time            < min_p_on_time  (only with arrive_by: without a
                                                              deadline "on time" means nothing)

Exactly at the limit passes. A journey breaking several limits is reported with the first one in
the order above. A journey whose cost is unknown (a paid leg without any price) carries only the
priced part in total_cost_inr: it fails max_cost_inr only when that known part already exceeds
the budget; otherwise it stays and the ranking puts it after the journeys with a known cost.

For "nothing passes" every violation also gets a size, as a fraction of its limit so different
limits can be added up: 20 % over budget = 0.20, 30 % over the walking limit
= 0.30, 6 points under the on-time target of 0.70 = 0.086, and lateness counts per hour
(15 minutes late = 0.25).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from app.agents.decision.candidate import Candidate
from app.schemas.common import Constraints

REASONS = ("over_budget", "too_late", "over_walk_limit", "low_on_time_prob")


@dataclass(frozen=True)
class Violation:
    reason: str
    value: float  # what the journey has (rupees, minutes after midnight, metres, probability)
    limit: float  # what the user allowed
    excess: float  # size of the miss as a fraction of the limit (see module docstring)


def _minute_of_day(when: datetime) -> float:
    return when.hour * 60 + when.minute + when.second / 60


def violations(candidate: Candidate, constraints: Constraints) -> list[Violation]:
    """Every limit this journey breaks, in REASONS order (empty = it passes)."""
    m = candidate.m
    found: list[Violation] = []
    if constraints.max_cost_inr is not None and m.total_cost_inr > constraints.max_cost_inr:
        limit = constraints.max_cost_inr
        found.append(
            Violation(
                "over_budget", m.total_cost_inr, limit, (m.total_cost_inr - limit) / max(limit, 1)
            )
        )
    if constraints.arrive_by is not None and candidate.arrival_p50 > constraints.arrive_by:
        late_min = (candidate.arrival_p50 - constraints.arrive_by).total_seconds() / 60
        found.append(
            Violation(
                "too_late",
                _minute_of_day(candidate.arrival_p50),
                _minute_of_day(constraints.arrive_by),
                late_min / 60,
            )
        )
    if constraints.max_walk_m is not None and m.walk_m > constraints.max_walk_m:
        limit = constraints.max_walk_m
        found.append(
            Violation("over_walk_limit", m.walk_m, limit, (m.walk_m - limit) / max(limit, 1))
        )
    if (
        constraints.min_p_on_time is not None
        and constraints.arrive_by is not None
        and m.p_on_time < constraints.min_p_on_time
    ):
        target = constraints.min_p_on_time
        found.append(
            Violation(
                "low_on_time_prob", m.p_on_time, target, (target - m.p_on_time) / max(target, 0.01)
            )
        )
    return found


@dataclass(frozen=True)
class FilterResult:
    passed: list[Candidate]
    failed: list[tuple[Candidate, list[Violation]]]  # input order

    @property
    def removed(self) -> list[tuple[str, str]]:
        """(journey_id, reason) with the first broken limit, for FinalResponse.removed."""
        return [(c.id, v[0].reason) for c, v in self.failed]


def apply(candidates: Sequence[Candidate], constraints: Constraints) -> FilterResult:
    passed: list[Candidate] = []
    failed: list[tuple[Candidate, list[Violation]]] = []
    for candidate in candidates:
        broken = violations(candidate, constraints)
        if broken:
            failed.append((candidate, broken))
        else:
            passed.append(candidate)
    return FilterResult(passed, failed)


def total_excess(broken: Sequence[Violation]) -> float:
    """How far a journey is from passing: the sum of its violation sizes."""
    return sum(v.excess for v in broken)
