"""ScoredJourney: Scoring agent output (Document 2, s. 4) plus optional safety_factors (O4)."""

from __future__ import annotations

from pydantic import Field, PrivateAttr, model_validator

from app.schemas.common import (
    Accessibility,
    CrowdLevel,
    Metres,
    Minutes,
    ModelName,
    Probability,
    Rupees,
    StrictModel,
    UnitScore,
)


class Metrics(StrictModel):
    time_min_p50: Minutes
    time_min_p90: Minutes
    p_on_time: Probability
    total_cost_inr: Rupees
    cost_is_estimate: bool
    crowd_level: CrowdLevel
    crowd_score: UnitScore = Field(description="0 empty .. 1 packed; worst transit leg")
    seat_chance: Probability
    safety_score: UnitScore = Field(description="0 .. 1, 1 is safest; lowest segment or stop")
    walk_m: Metres
    accessibility: Accessibility
    safety_factors: dict[str, UnitScore] | None = Field(
        default=None, description="per-factor safety scores from the safety model (O4)"
    )

    @model_validator(mode="after")
    def _p90_not_below_p50(self) -> Metrics:
        if self.time_min_p90 < self.time_min_p50:
            raise ValueError("time_min_p90 must be >= time_min_p50")
        return self


class ScoredJourney(StrictModel):
    journey_id: str = Field(min_length=1)
    metrics: Metrics
    model_versions: dict[ModelName, str] = Field(
        default_factory=dict, description="model_version of every model that contributed"
    )
    # Internal, not in the contract: False when a paid leg had no price at all (fare model AND
    # stub failed). metrics.total_cost_inr then holds only the priced legs, cost_is_estimate is
    # true and the response carries the warning fare_unknown. The Decision agent never lets such
    # a journey look cheap: it is ranked after journeys with a known cost (Backend Guide 10.3).
    _cost_known: bool = PrivateAttr(default=True)
    _leg_details: dict[str, tuple[CrowdLevel | None, float | None]] = PrivateAttr(
        default_factory=dict
    )

    @property
    def cost_known(self) -> bool:
        return self._cost_known

    def mark_cost_unknown(self) -> None:
        self._cost_known = False

    @property
    def leg_details(self) -> dict[str, tuple[CrowdLevel | None, float | None]]:
        return self._leg_details

    def set_leg_details(
        self, details: dict[str, tuple[CrowdLevel | None, float | None]]
    ) -> None:
        self._leg_details = details
