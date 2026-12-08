"""Step 2, Pareto filter (Backend Guide section 9, Agent 7).

Journey B is dominated when some journey A is at least as good as B on ALL six criteria and
strictly better on at least one:

    time_min_p50 (lower)   total_cost_inr (lower)   crowd_score (lower)
    safety_score (higher)  walk_m (lower)           p_on_time (higher)

Whatever weights the user picks, a dominated journey can never score higher than the one that
dominates it, so dropping it only removes clutter. Two journeys with identical numbers do not
dominate each other (neither is strictly better), so both stay. Dominated journeys are logged but
not listed in the response's removed list (that list is for limits the user set).

A journey with an unknown cost (a paid leg without any price) is left out of the comparison: its
total_cost_inr is only the priced part, so it must neither beat another journey on cost nor be
dropped for a number nobody knows. It always stays; the ranking puts it last.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence

from app.agents.decision.candidate import Candidate
from app.schemas.scoring import Metrics

log = logging.getLogger(__name__)

# (name, getter, True when higher is better)
CRITERIA: tuple[tuple[str, Callable[[Metrics], float], bool], ...] = (
    ("time_min_p50", lambda m: m.time_min_p50, False),
    ("total_cost_inr", lambda m: m.total_cost_inr, False),
    ("crowd_score", lambda m: m.crowd_score, False),
    ("safety_score", lambda m: m.safety_score, True),
    ("walk_m", lambda m: float(m.walk_m), False),
    ("p_on_time", lambda m: m.p_on_time, True),
)


def dominates(a: Metrics, b: Metrics) -> bool:
    """True when a is at least as good as b everywhere and strictly better somewhere."""
    strictly_better = False
    for _, get, higher_is_better in CRITERIA:
        x, y = get(a), get(b)
        if higher_is_better:
            x, y = -x, -y  # turn every criterion into "lower is better"
        if x > y:
            return False
        if x < y:
            strictly_better = True
    return strictly_better


def front(candidates: Sequence[Candidate]) -> tuple[list[Candidate], list[tuple[str, str]]]:
    """(kept in input order, [(dropped_id, dominated_by_id)])."""
    kept: list[Candidate] = []
    dropped: list[tuple[str, str]] = []
    comparable = [c for c in candidates if c.cost_known]
    for b in candidates:
        if not b.cost_known:
            kept.append(b)
            continue
        winner = next((a for a in comparable if a is not b and dominates(a.m, b.m)), None)
        if winner is None:
            kept.append(b)
        else:
            dropped.append((b.id, winner.id))
            log.info("pareto: %s dominated by %s", b.id, winner.id)
    return kept, dropped
