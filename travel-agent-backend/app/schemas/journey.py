"""Journey and Leg: Route planner output, enriched by the Last-mile agent (Document 2, s. 4).

Display fields from open item O3 (stop_name, lat, lon, route_short_name, polyline) are optional and
never change the contract fields.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import Field, model_validator

from app.schemas.common import (
    TRANSIT_MODES,
    Accessibility,
    City,
    CrowdLevel,
    IstDatetime,
    Metres,
    Minutes,
    Mode,
    NonNegInt,
    PrefixedId,
    Probability,
    Rupees,
    StrictModel,
    city_from_id,
)


class LegEndpoint(StrictModel):
    """Where a leg starts or ends: a GTFS stop (stop_id) or a free point (lat, lon)."""

    stop_id: PrefixedId | None = None
    name: str | None = None
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lon: float | None = Field(default=None, ge=-180.0, le=180.0)
    stop_name: str | None = Field(default=None, description="display only (O3)")

    @model_validator(mode="after")
    def _located(self) -> LegEndpoint:
        if (self.lat is None) != (self.lon is None):
            raise ValueError("lat and lon must be given together")
        if self.stop_id is None and self.lat is None:
            raise ValueError("endpoint needs a stop_id or both lat and lon")
        return self


class Leg(StrictModel):
    leg_id: str = Field(min_length=1)
    mode: Mode
    route_id: PrefixedId | None = None
    trip_id: PrefixedId | None = None
    from_: LegEndpoint = Field(alias="from")
    to: LegEndpoint
    depart: IstDatetime
    arrive: IstDatetime
    distance_m: Metres
    stop_sequence: int | None = Field(default=None, ge=1)
    stops_total: int | None = Field(default=None, ge=1)
    route_short_name: str | None = Field(default=None, description="display only (O3)")
    crowd_level: CrowdLevel | None = Field(default=None, description="display only (O3)")
    cost_inr: Rupees | None = Field(default=None, description="display only (O3)")

    @model_validator(mode="after")
    def _consistent(self) -> Leg:
        if self.arrive < self.depart:
            raise ValueError(f"leg {self.leg_id}: arrive is before depart")
        if self.mode in TRANSIT_MODES and self.route_id is None:
            raise ValueError(f"leg {self.leg_id}: transit legs need a route_id")
        if (
            self.stop_sequence is not None
            and self.stops_total is not None
            and self.stop_sequence > self.stops_total
        ):
            raise ValueError(f"leg {self.leg_id}: stop_sequence exceeds stops_total")
        return self

    def prefixed_ids(self) -> list[str]:
        candidates = (self.route_id, self.trip_id, self.from_.stop_id, self.to.stop_id)
        return [i for i in candidates if i is not None]


class MileLeg(StrictModel):
    """first_mile / last_mile block produced by the Last-mile agent."""

    mode: Mode
    distance_m: Metres
    duration_min: Minutes
    cost_inr: Rupees
    wait_p50_min: Minutes = 0.0
    availability_prob: Probability | None = None
    is_estimate: bool = False
    accessibility: Accessibility | None = None

    @model_validator(mode="after")
    def _door_to_door_modes(self) -> MileLeg:
        if self.mode in TRANSIT_MODES:
            raise ValueError("first/last mile is walk, auto or cab, not a transit mode")
        return self


class NextDeparture(StrictModel):
    """A later bus/train for the same journey: same legs, same stops, departing later.

    Added after Document 2 (additive and optional). Agent 6 compares these with the journey's own
    departure to decide take-now or wait.
    """

    trip_id: PrefixedId = Field(
        description="trip of the first transit leg", examples=["PUN:125_0819_01"]
    )
    depart: IstDatetime = Field(description="when that vehicle leaves the boarding stop")
    arrive: IstDatetime = Field(description="arrival at the destination when taking it")

    @model_validator(mode="after")
    def _order(self) -> NextDeparture:
        if self.arrive < self.depart:
            raise ValueError(f"next departure {self.trip_id}: arrive is before depart")
        return self


class Journey(StrictModel):
    journey_id: str = Field(min_length=1)
    city: City | None = Field(
        default=None,
        description="Derived from the ID prefix when omitted; required for road-only journeys.",
    )
    legs: list[Leg] = Field(min_length=1)
    transfers: NonNegInt
    scheduled_total_min: Minutes
    # Filled by the Last-mile agent (Agent 4); absent straight after the Route planner.
    first_mile: MileLeg | None = None
    last_mile: MileLeg | None = None
    variants: list[str] = Field(default_factory=list)
    polyline: str | None = Field(default=None, description="encoded polyline, display only (O3)")
    next_departures: list[NextDeparture] = Field(
        default_factory=list,
        max_length=3,
        description=(
            "Up to 3 later departures of this same journey (same legs and stops), earliest "
            "first; empty for walk, auto and cab journeys. Optional, added after Document 2."
        ),
    )

    @model_validator(mode="after")
    def _city_and_order(self) -> Journey:
        ids = [i for leg in self.legs for i in leg.prefixed_ids()]
        ids += [nd.trip_id for nd in self.next_departures]
        cities = {city_from_id(i) for i in ids}
        if len(cities) > 1:
            raise ValueError(f"legs mix cities: {sorted(c.value for c in cities)}")
        derived = next(iter(cities), None)
        if self.city is None:
            if derived is None:
                raise ValueError("city is required when no leg carries a prefixed GTFS ID")
            self.city = derived
        elif derived is not None and City(self.city) != derived:
            raise ValueError(
                f"city {City(self.city).value} does not match ID prefix {derived.value}"
            )

        for prev, nxt in zip(self.legs, self.legs[1:], strict=False):
            if nxt.depart < prev.arrive:
                raise ValueError(f"leg {nxt.leg_id} departs before leg {prev.leg_id} arrives")

        if self.next_departures:
            boarding = next((leg for leg in self.legs if leg.mode in TRANSIT_MODES), None)
            if boarding is None:
                raise ValueError("next_departures needs a transit leg")
            times = [boarding.depart, *(nd.depart for nd in self.next_departures)]
            if any(later <= earlier for earlier, later in zip(times, times[1:], strict=False)):
                raise ValueError("next_departures must be later than the journey's, in order")
        return self

    @property
    def depart(self) -> datetime:
        return self.legs[0].depart

    @property
    def arrive(self) -> datetime:
        return self.legs[-1].arrive
