"""What-if and latest safe departure (Backend Guide section 9, Agent 6 steps 6 and 7). Pure code.

What-if: the same journeys, the same models, a different time. Offsets (Document 2):
    0             "Leave now"       the plan as ranked (not re-scored: same models, same time)
    20            "Leave +20 min"   any whole number of minutes works
    "peak"        "Peak"            the busiest moment of the current or next peak window
    "after_peak"  "After peak"      the end of that window          (both from peak_hours.py)
resolve_offsets() turns them into departure times from `now`; an offset that lands on a time
already listed (for example "peak" while we are inside the peak) or has no peak left today is
skipped, so the rows are always distinct.

A journey is moved in time with shift(): every leg by the same amount. The timetable is not
asked again (the guide: "the same models are called with a different time"), so a moved bus
leg is an estimate of a similar bus at that time; the delay, crowd, eta and fare models see the
new time and answer for it (peak extra delay, fuller buses, night surcharge...).

Each row shows the best of the top journeys at that time (best_option): the journeys that still
meet the user's hard limits, ranked with the user's weights exactly as the Decision agent does;
if none meets them, the one closest to meeting them.

Latest safe departure: step the departure back from the latest time that could still make the
deadline on the timetable (arrive_by - scheduled duration) towards `now`, and return the first
(= latest) departure whose p_on_time meets min_p_on_time. safe_grid() lists the steps: 5 minutes
apart on the clock, wider when the gap to `now` is long (never more than MAX_STEPS + 1 points,
`now` always included). All steps are scored in one batch per model, then latest_safe() walks
them latest first.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from app.agents.decision import filter as limits
from app.agents.decision import pareto, ranker
from app.agents.decision.candidate import Candidate
from app.agents.next_bus_whatif import peak_hours
from app.schemas.common import IST, City
from app.schemas.journey import Journey
from app.schemas.request import ParsedRequest

Offset = int | str  # minutes, "peak" or "after_peak"
DEFAULT_OFFSETS: tuple[Offset, ...] = (0, 20, "peak", "after_peak")
LABELS = {"peak": "Peak", "after_peak": "After peak"}

STEP_MIN = 5
MAX_STEPS = 24


@dataclass(frozen=True)
class WhatIfTime:
    label: str
    depart: datetime  # when the user leaves
    shift_min: float  # minutes after `now`


def label_for(offset: Offset) -> str:
    if isinstance(offset, str):
        return LABELS[offset]
    return "Leave now" if offset == 0 else f"Leave +{offset} min"


def resolve_offsets(
    now: datetime, city: City | str, offsets: Sequence[Offset] = DEFAULT_OFFSETS
) -> list[WhatIfTime]:
    now = now.astimezone(IST)
    out: list[WhatIfTime] = []
    for offset in offsets:
        if offset == "peak":
            when = peak_hours.peak_departure(city, now)
        elif offset == "after_peak":
            when = peak_hours.after_peak_departure(city, now)
        elif isinstance(offset, int) and offset >= 0:
            when = now + timedelta(minutes=offset)
        else:
            raise ValueError(f"unknown what-if offset {offset!r}")
        if when is None or any(t.depart == when for t in out):
            continue
        shift = round((when - now).total_seconds() / 60.0, 1)
        out.append(WhatIfTime(label_for(offset), when, shift))
    return out


def shift(journey: Journey, minutes: float, journey_id: str | None = None) -> Journey:
    """The same journey `minutes` later (earlier if negative); later departures dropped."""
    delta = timedelta(minutes=minutes)
    data: dict[str, Any] = journey.model_dump(by_alias=True)
    for leg in data["legs"]:
        leg["depart"] += delta
        leg["arrive"] += delta
    data["next_departures"] = []
    data["journey_id"] = journey_id or f"{journey.journey_id}+{minutes:g}"
    return Journey.model_validate(data)


# --------------------------------------------------------------------------- ranking


def rank(candidates: Sequence[Candidate], parsed: ParsedRequest) -> list[Candidate]:
    """The Decision agent's order (filter, Pareto, weighted score), without the rank model.

    When nothing meets the hard limits: every candidate, closest to meeting them first.
    """
    checked = limits.apply(candidates, parsed.constraints)
    if checked.passed:
        kept, _ = pareto.front(checked.passed)
        return [s.candidate for s in ranker.score_all(kept, parsed.weights)]
    nearest = sorted(
        checked.failed,
        key=lambda cv: (limits.total_excess(cv[1]), cv[0].m.time_min_p50, cv[0].id),
    )
    return [c for c, _ in nearest]


def best_option(candidates: Sequence[Candidate], parsed: ParsedRequest) -> Candidate | None:
    ordered = rank(candidates, parsed)
    return ordered[0] if ordered else None


# --------------------------------------------------------------------------- latest safe


def _floor_to_step(when: datetime, step_min: int) -> datetime:
    local = when.astimezone(IST).replace(second=0, microsecond=0)
    return local - timedelta(minutes=local.minute % step_min)


def safe_grid(
    journey: Journey, now: datetime, arrive_by: datetime, max_steps: int = MAX_STEPS
) -> list[datetime]:
    """Departure times to try, latest first, from the latest useful one back to `now`."""
    now = now.astimezone(IST)
    duration = journey.arrive - journey.depart
    latest = arrive_by.astimezone(IST) - duration
    if latest <= now:
        return [now]
    span_min = (latest - now).total_seconds() / 60.0
    step = max(STEP_MIN, STEP_MIN * math.ceil(span_min / max_steps / STEP_MIN))
    grid: list[datetime] = []
    when = _floor_to_step(latest, STEP_MIN)
    while when > now:
        grid.append(when)
        when -= timedelta(minutes=step)
    grid.append(now)
    return grid


def latest_safe(points: Sequence[tuple[datetime, float]], min_p_on_time: float) -> datetime | None:
    """Step back from the latest departure; the first one meeting min_p_on_time, else None."""
    for when, p_on_time in sorted(points, key=lambda pt: pt[0], reverse=True):
        if p_on_time >= min_p_on_time:
            return when
    return None
