"""Display fields for the app (open item O3): stop_name, lat, lon, route_short_name, polyline.

Display only: no contract field changes, and nothing here affects ranking.

- stop_name from the stops table in the user's language (name_hi / name_mr, else name);
- lat / lon of a stop endpoint from stops.geom when the planner did not give them;
- route_short_name from routes.short_name when the planner did not give it;
- Journey.polyline: ONE Google encoded polyline (precision 5) for the whole journey, the same
  format as before. Built leg by leg in travel order from OTP's leg shapes (legGeometry, kept in
  the request's LegShapes book by the Route planner and the Last-mile agent; see
  app/agents/route_planner/shapes.py). A leg OTP gave no shape for (or every leg, without a
  book) falls back to the straight line between its two endpoints.

The table read is one query per table for the whole response (lookup_display). Without a database
the planner's own names stay and the polyline is still drawn from the coordinates it has.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.route_planner.shapes import LegShapes, journey_points
from app.data.models import Route, Stop
from app.schemas.common import Language
from app.schemas.journey import Journey, LegEndpoint
from app.utils.polyline import encode_polyline

__all__ = ["encode_polyline", "journey_points"]  # re-exported: older imports and the tests


@dataclass(frozen=True)
class StopInfo:
    name: str
    lat: float
    lon: float
    name_hi: str | None = None
    name_mr: str | None = None

    def name_in(self, lang: Language | str) -> str:
        localised = {"hi": self.name_hi, "mr": self.name_mr}.get(str(lang))
        return localised or self.name


@dataclass
class DisplayData:
    stops: dict[str, StopInfo] = field(default_factory=dict)
    routes: dict[str, str] = field(default_factory=dict)  # route_id -> short_name


DisplayLookup = Callable[[set[str], set[str]], Awaitable[DisplayData]]


def ids_in(journeys: Iterable[Journey]) -> tuple[set[str], set[str]]:
    """(stop_ids, route_ids) used by the journeys."""
    stops: set[str] = set()
    routes: set[str] = set()
    for journey in journeys:
        for leg in journey.legs:
            stops.update(s for s in (leg.from_.stop_id, leg.to.stop_id) if s)
            if leg.route_id:
                routes.add(leg.route_id)
    return stops, routes


def db_lookup(sessions: async_sessionmaker[AsyncSession]) -> DisplayLookup:
    async def lookup(stop_ids: set[str], route_ids: set[str]) -> DisplayData:
        from app.data.sqlite_compat import parse_wkt_point

        data = DisplayData()
        async with sessions() as session:
            bind = session.get_bind()
            is_sqlite = bind is not None and bind.dialect.name == "sqlite"
            if stop_ids:
                if is_sqlite:
                    rows = await session.execute(
                        select(
                            Stop.stop_id,
                            Stop.name,
                            Stop.geom,
                            Stop.name_hi,
                            Stop.name_mr,
                        ).where(Stop.stop_id.in_(stop_ids))
                    )
                    for stop_id, name, geom_wkt, name_hi, name_mr in rows:
                        coords = parse_wkt_point(geom_wkt)
                        if coords is not None:
                            data.stops[stop_id] = StopInfo(
                                name, coords[0], coords[1], name_hi, name_mr
                            )
                else:
                    rows = await session.execute(
                        select(
                            Stop.stop_id,
                            Stop.name,
                            func.ST_Y(Stop.geom),
                            func.ST_X(Stop.geom),
                            Stop.name_hi,
                            Stop.name_mr,
                        ).where(Stop.stop_id.in_(stop_ids))
                    )
                    for stop_id, name, lat, lon, name_hi, name_mr in rows:
                        data.stops[stop_id] = StopInfo(
                            name, float(lat), float(lon), name_hi, name_mr
                        )
            if route_ids:
                rows = await session.execute(
                    select(Route.route_id, Route.short_name).where(Route.route_id.in_(route_ids))
                )
                data.routes = {route_id: short for route_id, short in rows}
        return data

    return lookup


# --------------------------------------------------------------------------- enrichment


def _endpoint(end: LegEndpoint, data: DisplayData, lang: Language | str) -> LegEndpoint:
    info = data.stops.get(end.stop_id) if end.stop_id else None
    if info is None:
        return end
    update: dict[str, object] = {"stop_name": info.name_in(lang)}
    if end.lat is None:
        update.update(lat=info.lat, lon=info.lon)
    return end.model_copy(update=update)


def enrich(
    journey: Journey, data: DisplayData, lang: Language | str, shapes: LegShapes | None = None
) -> Journey:
    legs = []
    for leg in journey.legs:
        update: dict[str, object] = {
            "from_": _endpoint(leg.from_, data, lang),
            "to": _endpoint(leg.to, data, lang),
        }
        if leg.route_short_name is None and leg.route_id in data.routes:
            update["route_short_name"] = data.routes[leg.route_id]
        legs.append(leg.model_copy(update=update))
    enriched = journey.model_copy(update={"legs": legs})
    points = journey_points(enriched, shapes)
    if journey.polyline is None and len(points) >= 2:
        enriched = enriched.model_copy(update={"polyline": encode_polyline(points)})
    return enriched


def enrich_all(
    journeys: Sequence[Journey],
    data: DisplayData,
    lang: Language | str,
    shapes: LegShapes | None = None,
) -> list[Journey]:
    return [enrich(j, data, lang, shapes) for j in journeys]
