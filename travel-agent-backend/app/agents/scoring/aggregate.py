"""How leg results combine into journey metrics (Backend Guide section 10.3). Pure functions.

Every rule of the 10.3 table, in plain words:

time_min_p50   Add up the journey: walking at WALK_SPEED_M_PER_MIN, each bus/metro/train leg's
               timetable minutes plus its typical delay (delay_p50), each auto/cab ride's
               typical road time (eta_p50), the expected wait for an auto/cab mile
               (first_mile / last_mile wait_p50) and the timetable gaps between legs (waiting at
               a stop or for a transfer). The gap in front of an auto/cab mile is NOT added: the
               Last-mile agent put exactly the auto wait there, which is already counted.
time_min_p90   The same sum with the bad-day values (delay_p90, eta_p90). Auto/cab waits use
               wait_p50 here too, because the journey only carries the p50 wait.
slack_min      Spare minutes: arrive_by minus the timetable arrival (walking and last mile
               included). Without arrive_by: DEFAULT_SLACK_MIN.
p_on_time      Bus/metro/train journeys: the LOWEST on-time chance of their transit legs (one late
               leg is enough to be late). Journeys without transit (walk, auto, cab): a straight
               line through (p50, 0.5) and (p90, 0.9) evaluated at the time available, clipped
               to 0.02..0.98. Time available = arrive_by - departure, else p50 + DEFAULT_SLACK.
total_cost     Every paid leg: the fare model's price for bus/metro/train and direct auto/cab
               legs, plus the auto/cab miles the Last-mile agent already priced.
               cost_is_estimate is true as soon as ONE of those prices is an estimate.
               A paid leg with no price at all (model and stub both failed) is never counted
               as Rs 0: the cost is marked unknown (is_known false, is_estimate true), the
               total holds only the priced legs and the response warns fare_unknown.
crowd          The WORST transit leg (highest crowd_score) gives crowd_level, crowd_score and
               seat_chance: you stand on your most packed bus. No transit: Low, 0, seat 1.
               Transit with no crowd answer at all: neutral Medium, 0.5, seat 0.5.
               crowd_score = load_pct / 100. Metro and train have no crowd model yet (open item
               O6): a table by mode and hour gives the load, always marked as an estimate.
safety_score   The LOWEST score of every stop used and every walk or road leg: a trip is as safe
               as its weakest point. Its factors become metrics.safety_factors (why it scored so).
walk_m         All walking legs added up.
accessibility  step_free only if every walking leg is step-free (an unknown walk is not);
               footpath_quality is the worst walking leg; no walking at all is step-free, good.
night mode     On between sunset and sunrise in the city (utils/sunset.py) or when the user
               switched it on. It never changes the time sent to the safety model; it selects
               the night weight profile when the user set no weights (used by the ranking).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from app.schemas.common import (
    DEFAULT_WEIGHTS,
    NIGHT_WEIGHTS,
    ROAD_MODES,
    TRANSIT_MODES,
    Accessibility,
    City,
    CrowdLevel,
    FootpathQuality,
    Mode,
    NightMode,
    Weights,
)
from app.schemas.journey import Journey, Leg, MileLeg
from app.stubs._base import is_night, is_peak, is_shoulder
from app.utils.sunset import is_dark

P_MIN, P_MAX = 0.02, 0.98
QUALITY_RANK: dict[FootpathQuality, int] = {"good": 0, "fair": 1, "poor": 2}
NO_WALK = Accessibility(step_free=True, footpath_quality="good", is_known=True)
UNKNOWN_WALK = Accessibility(step_free=False, footpath_quality="fair", is_known=False)

# Open item O6: load_pct by mode and hour until the crowd model covers metro and train.
RAIL_CROWD_VERSION = "rail-crowd-v0.1.0-table"
RAIL_LOAD_PCT: dict[str, dict[str, float]] = {
    "metro": {"peak": 75.0, "shoulder": 55.0, "day": 35.0, "night": 15.0},
    "train": {"peak": 95.0, "shoulder": 70.0, "day": 45.0, "night": 20.0},
}


@dataclass(frozen=True)
class CrowdOutcome:
    load_pct: float
    crowd_level: CrowdLevel
    seat_chance: float
    is_estimate: bool = False

    @property
    def crowd_score(self) -> float:
        return round(self.load_pct / 100.0, 2)


@dataclass(frozen=True)
class SafetyOutcome:
    score: float
    factors: Mapping[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class LegOutcome:
    """What the models said about one leg (fields stay None when not applicable or missing)."""

    delay_p50: float | None = None
    delay_p90: float | None = None
    p_on_time: float | None = None
    eta_p50: float | None = None
    eta_p90: float | None = None
    crowd: CrowdOutcome | None = None
    fare_inr: float | None = None
    fare_is_estimate: bool = False


# --------------------------------------------------------------------------- helpers


def kind(leg: Leg) -> str:
    """ "walk", "transit" or "road" for one leg."""
    mode = str(leg.mode)
    if mode in TRANSIT_MODES:
        return "transit"
    if mode in ROAD_MODES:
        return "road"
    return "walk"


def minutes(leg: Leg) -> float:
    return (leg.arrive - leg.depart).total_seconds() / 60.0


def road_miles(journey: Journey) -> dict[str, MileLeg]:
    """{leg_id: mile} for auto/cab legs that ARE the journey's first or last mile."""
    found: dict[str, MileLeg] = {}
    ends = ((journey.first_mile, journey.legs[0]), (journey.last_mile, journey.legs[-1]))
    for mile, leg in ends:
        if mile is not None and str(mile.mode) in ROAD_MODES and str(leg.mode) == str(mile.mode):
            found[leg.leg_id] = mile
    return found


def clip(x: float, lo: float = P_MIN, hi: float = P_MAX) -> float:
    return max(lo, min(hi, x))


# --------------------------------------------------------------------------- time and on-time


def time_min(
    journey: Journey,
    outcomes: Mapping[str, LegOutcome],
    walk_speed_m_per_min: float,
    *,
    quantile: str = "p50",
) -> float:
    """time_min_p50 (quantile="p50") or time_min_p90 (quantile="p90") of one journey."""
    miles = road_miles(journey)
    total = 0.0
    previous: Leg | None = None
    for leg in journey.legs:
        out = outcomes.get(leg.leg_id, LegOutcome())
        if previous is not None and leg.leg_id not in miles:
            total += max(0.0, (leg.depart - previous.arrive).total_seconds() / 60.0)  # waiting
        k = kind(leg)
        if k == "walk":
            total += leg.distance_m / walk_speed_m_per_min
        elif k == "transit":
            delay = out.delay_p50 if quantile == "p50" else out.delay_p90
            total += minutes(leg) + (delay or 0.0)
        else:
            eta = out.eta_p50 if quantile == "p50" else out.eta_p90
            total += eta if eta is not None else minutes(leg)
        previous = leg
    total += sum(m.wait_p50_min for m in miles.values())
    return round(total, 1)


def slack_min(journey: Journey, arrive_by: datetime | None, default_slack_min: float) -> float:
    if arrive_by is None:
        return float(default_slack_min)
    return round((arrive_by - journey.arrive).total_seconds() / 60.0, 1)


def p_on_time_road(available_min: float, p50: float, p90: float) -> float:
    """The line through (p50, 0.5) and (p90, 0.9) at `available_min`, clipped to 0.02..0.98."""
    if p90 <= p50:  # no spread: on time exactly when the time available covers p50
        return P_MAX if available_min >= p50 else P_MIN
    return round(clip(0.5 + 0.4 * (available_min - p50) / (p90 - p50)), 2)


def p_on_time(
    journey: Journey,
    outcomes: Mapping[str, LegOutcome],
    time_p50: float,
    time_p90: float,
    arrive_by: datetime | None,
    default_slack_min: float,
) -> float:
    transit = [leg for leg in journey.legs if kind(leg) == "transit"]
    leg_p = [outcomes.get(leg.leg_id, LegOutcome()).p_on_time for leg in transit]
    if transit and all(p is not None for p in leg_p):
        return round(clip(min(p for p in leg_p if p is not None)), 2)
    if arrive_by is not None:
        available = (arrive_by - journey.depart).total_seconds() / 60.0
    else:
        available = time_p50 + default_slack_min
    return p_on_time_road(available, time_p50, time_p90)


# --------------------------------------------------------------------------- money


@dataclass(frozen=True)
class Cost:
    total_inr: float  # the priced legs only when is_known is False
    is_estimate: bool
    is_known: bool = True  # False: at least one paid leg has no price at all


def total_cost(journey: Journey, outcomes: Mapping[str, LegOutcome]) -> Cost:
    """The journey's cost; a paid leg without any price makes it unknown (never Rs 0)."""
    miles = road_miles(journey)
    total, estimate, known = 0.0, False, True
    for leg in journey.legs:
        if kind(leg) == "walk":
            continue
        if leg.leg_id in miles:
            total += miles[leg.leg_id].cost_inr
            estimate |= miles[leg.leg_id].is_estimate
            continue
        out = outcomes.get(leg.leg_id, LegOutcome())
        if out.fare_inr is None:
            estimate, known = True, False  # never invent a price: flag it
            continue
        total += out.fare_inr
        estimate |= out.fare_is_estimate
    return Cost(round(total, 2), estimate, known)


# --------------------------------------------------------------------------- crowd


def level_for(load_pct: float) -> CrowdLevel:
    if load_pct < 40:
        return CrowdLevel.Low
    return CrowdLevel.Medium if load_pct < 70 else CrowdLevel.High


def seat_for(load_pct: float) -> float:
    return round(clip((85.0 - load_pct) / 85.0), 2)


def rail_crowd(mode: str, when: datetime) -> CrowdOutcome:
    """Metro/train rule table by mode and hour (O6); always an estimate."""
    hour = when.hour
    band = (
        "night"
        if is_night(hour)
        else "peak"
        if is_peak(hour)
        else "shoulder"
        if is_shoulder(hour)
        else "day"
    )
    load = RAIL_LOAD_PCT.get(mode, RAIL_LOAD_PCT["metro"])[band]
    return CrowdOutcome(load, level_for(load), seat_for(load), is_estimate=True)


def crowd(journey: Journey, outcomes: Mapping[str, LegOutcome]) -> tuple[CrowdLevel, float, float]:
    """(crowd_level, crowd_score, seat_chance) of the worst transit leg; Low/0/1 without transit."""
    legs = [
        outcomes.get(leg.leg_id, LegOutcome()).crowd
        for leg in journey.legs
        if kind(leg) == "transit"
    ]
    if not legs:
        return CrowdLevel.Low, 0.0, 1.0  # walk, auto or cab: nobody to share a seat with
    known = [c for c in legs if c is not None]
    if not known:  # transit, but no answer at all: neutral, never "empty bus"
        return CrowdLevel.Medium, 0.5, 0.5
    worst = max(known, key=lambda c: c.crowd_score)  # first one wins a tie
    return worst.crowd_level, worst.crowd_score, worst.seat_chance


# --------------------------------------------------------------------------- safety


def safety(points: Sequence[SafetyOutcome]) -> tuple[float, dict[str, float] | None]:
    """(lowest score, factors of that point); (0.5, None) when nothing could be scored."""
    if not points:
        return 0.5, None
    weakest = min(points, key=lambda p: p.score)
    return round(weakest.score, 2), dict(weakest.factors) or None


# --------------------------------------------------------------------------- walking


def walk_m(journey: Journey) -> int:
    return sum(leg.distance_m for leg in journey.legs if kind(leg) == "walk")


def accessibility(journey: Journey) -> Accessibility:
    """Over all walking legs: step-free only if every one is, footpath = the worst one."""
    walks = [i for i, leg in enumerate(journey.legs) if kind(leg) == "walk"]
    if not walks:
        return NO_WALK
    known: list[Accessibility] = []
    for i in walks:
        mile = (
            journey.first_mile
            if i == 0
            else journey.last_mile
            if i == len(journey.legs) - 1
            else None
        )
        if mile is not None and str(mile.mode) == Mode.walk.value:
            known.append(mile.accessibility or NO_WALK)  # a 0 m walk has nothing to check
        elif journey.legs[i].distance_m == 0:
            known.append(NO_WALK)
        else:
            known.append(UNKNOWN_WALK)  # e.g. a transfer walk: no tags for it yet
    worst = max((a.footpath_quality for a in known), key=QUALITY_RANK.__getitem__)
    return Accessibility(
        step_free=all(a.step_free for a in known),
        footpath_quality=worst,
        is_known=all(a.is_known for a in known),
    )


# --------------------------------------------------------------------------- night mode


def night_mode(
    city: City | str, when: datetime, override: bool = False, saved: NightMode = "auto"
) -> bool:
    """Night mode for one request (it only picks the night weights profile, see weights_for).

    override: ui_overrides.night_mode true switches it on for this request. Otherwise the saved
    preference (user_preferences.night_mode) decides: on, off, or auto = between sunset and
    sunrise in the city. The app sends night_mode false whenever its toggle is not on, so false
    means "no override" (Backend Guide 10.3), never "off for this request".
    The safety model always gets the real time of day, whatever this says.
    """
    if override or saved == "on":
        return True
    if saved == "off":
        return False
    return is_dark(city, when)


def weights_for(user_weights: Weights | None, night: bool) -> Weights:
    """The user's weights when they set any; otherwise the night or day app profile."""
    if user_weights is not None:
        return user_weights
    return NIGHT_WEIGHTS if night else DEFAULT_WEIGHTS
