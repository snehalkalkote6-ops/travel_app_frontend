"""SQLite compatibility layer & automatic local seed for standalone runs without PostgreSQL/PostGIS.

When DATABASE_URL uses PostgreSQL + PostGIS, every type and query uses native Postgres/PostGIS.
When DATABASE_URL uses SQLite (sqlite+aiosqlite:///...), this module maps JSONB/ARRAY/Geometry to
SQLite-compatible types, preserves timezone-aware datetimes, and auto-seeds Pune/Mumbai/Nashik
stops, routes, headways, gazetteer landmarks, and the demo user on startup.
"""

from __future__ import annotations

import csv
import importlib.util
import json
import logging
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import ARRAY, JSON, DateTime, Text, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.types import TypeDecorator

from app.core.config import get_settings
from app.core.security import new_user_id, phone_hash
from app.schemas.common import IST

log = logging.getLogger(__name__)

BACKEND_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_ROOT.parent
GAZETTEER_SEED = BACKEND_ROOT / "data" / "gazetteer_pune_seed.csv"
SAMPLE_DATA_PY = PROJECT_ROOT / "travel-agent" / "app" / "sample_data.py"

_WKT_POINT_RE = re.compile(r"POINT\s*\(\s*([-+]?\d+(?:\.\d+)?)\s+([-+]?\d+(?:\.\d+)?)\s*\)", re.I)


@compiles(Geometry, "sqlite")
def _compile_geometry_sqlite(element: Any, compiler: Any, **kw: Any) -> str:
    return "TEXT"


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(element: Any, compiler: Any, **kw: Any) -> str:
    return "JSON"


@compiles(ARRAY, "sqlite")
def _compile_array_sqlite(element: Any, compiler: Any, **kw: Any) -> str:
    return "JSON"


class TZDateTime(TypeDecorator[datetime]):
    """Timezone-aware DateTime on both PostgreSQL and SQLite."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def load_dialect_impl(self, dialect: Any) -> Any:
        return dialect.type_descriptor(DateTime(timezone=True))

    def process_bind_param(self, value: datetime | None, dialect: Any) -> Any:
        if value is not None and dialect.name == "sqlite":
            if value.tzinfo is None:
                return value.replace(tzinfo=IST).astimezone(UTC).replace(tzinfo=None)
            return value.astimezone(UTC).replace(tzinfo=None)
        return value

    def process_result_value(self, value: Any, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if isinstance(value, str):
            value = datetime.fromisoformat(value)
        if isinstance(value, datetime):
            if value.tzinfo is None:
                return value.replace(tzinfo=UTC).astimezone(IST)
            return value
        return None


class FlexJSONB(TypeDecorator[dict[str, Any]]):
    """JSONB on PostgreSQL, JSON on SQLite."""

    impl = JSONB
    cache_ok = True

    def load_dialect_impl(self, dialect: Any) -> Any:
        if dialect.name == "postgresql":
            return dialect.type_descriptor(JSONB())
        return dialect.type_descriptor(JSON())

    def process_bind_param(self, value: Any, dialect: Any) -> Any:
        return value

    def process_result_value(self, value: Any, dialect: Any) -> Any:
        if isinstance(value, str):
            return json.loads(value)
        return value


class FlexTextArray(TypeDecorator[list[str]]):
    """ARRAY(Text) on PostgreSQL, JSON list on SQLite."""

    impl = ARRAY(Text)
    cache_ok = True

    def load_dialect_impl(self, dialect: Any) -> Any:
        if dialect.name == "postgresql":
            return dialect.type_descriptor(ARRAY(Text()))
        return dialect.type_descriptor(JSON())

    def process_bind_param(self, value: Any, dialect: Any) -> Any:
        if dialect.name == "sqlite" and value is None:
            return []
        return value

    def process_result_value(self, value: Any, dialect: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            loaded = json.loads(value)
            return list(loaded) if isinstance(loaded, list) else []
        return list(value)


class FlexGeometry(TypeDecorator[Any]):
    """Geometry on PostgreSQL, WKT TEXT on SQLite (avoids SpatiaLite RecoverGeometryColumn DDL)."""

    impl = Text
    cache_ok = True

    def __init__(self, geometry_type: str = "POINT", srid: int = 4326) -> None:
        super().__init__()
        self.geometry_type = geometry_type
        self.srid = srid

    def load_dialect_impl(self, dialect: Any) -> Any:
        if dialect.name == "postgresql":
            return dialect.type_descriptor(
                Geometry(geometry_type=self.geometry_type, srid=self.srid, spatial_index=False)
            )
        return dialect.type_descriptor(Text())


def format_wkt_point(lat: float, lon: float) -> str:
    return f"POINT({lon:.6f} {lat:.6f})"


def parse_wkt_point(value: Any) -> tuple[float, float] | None:
    """Return (lat, lon) from a WKT POINT string, or None."""
    if not isinstance(value, str):
        return None
    m = _WKT_POINT_RE.search(value)
    if not m:
        return None
    lon, lat = float(m.group(1)), float(m.group(2))
    return lat, lon


def _load_sample_data_module() -> Any | None:
    """Load travel-agent/app/sample_data.py cleanly without colliding with backend app."""
    if not SAMPLE_DATA_PY.is_file():
        return None
    try:
        import sys
        import types

        spec = importlib.util.spec_from_file_location("_travel_agent_sample_data", SAMPLE_DATA_PY)
        if not spec or not spec.loader:
            return None

        class _Coords:
            def __init__(self, lat: float, lon: float) -> None:
                self.lat = lat
                self.lon = lon

        old_app = sys.modules.get("app")
        old_app_schemas = sys.modules.get("app.schemas")
        need_shim = not hasattr(old_app_schemas, "CityName")
        saved_attrs: dict[str, Any] = {}
        inserted_dummy_app = False
        inserted_dummy_schemas = False
        if need_shim:
            if old_app is None:
                dummy_app = types.ModuleType("app")
                dummy_app.__path__ = []
                sys.modules["app"] = dummy_app
                inserted_dummy_app = True
            if old_app_schemas is not None:
                saved_attrs = {
                    k: getattr(old_app_schemas, k, None)
                    for k in ("CityName", "Coords", "TravelMode")
                }
                old_app_schemas.CityName = str  # type: ignore[attr-defined]
                old_app_schemas.TravelMode = str  # type: ignore[attr-defined]
                old_app_schemas.Coords = _Coords  # type: ignore[attr-defined]
            else:
                dummy_schemas = types.ModuleType("app.schemas")
                dummy_schemas.CityName = str  # type: ignore[attr-defined]
                dummy_schemas.TravelMode = str  # type: ignore[attr-defined]
                dummy_schemas.Coords = _Coords  # type: ignore[attr-defined]
                sys.modules["app.schemas"] = dummy_schemas
                inserted_dummy_schemas = True

        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        try:
            spec.loader.exec_module(mod)
            return mod
        finally:
            sys.modules.pop(spec.name, None)
            if need_shim:
                if inserted_dummy_schemas:
                    sys.modules.pop("app.schemas", None)
                elif old_app_schemas is not None:
                    for k, v in saved_attrs.items():
                        if v is None:
                            delattr(old_app_schemas, k)
                        else:
                            setattr(old_app_schemas, k, v)
                if inserted_dummy_app:
                    sys.modules.pop("app", None)
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not load travel-agent sample_data.py: %s", exc)
    return None


async def ensure_sqlite_schema_and_seed(engine: AsyncEngine) -> None:
    """Create all SQLite tables if absent and seed demo user, gazetteer, stops, routes, headways."""
    from app.data.models import (
        Base,
        GazetteerEntry,
        Headway,
        Route,
        Stop,
        User,
        UserPreferences,
    )

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    cfg = get_settings()
    sm = async_sessionmaker(engine, expire_on_commit=False)
    async with sm() as session:
        # 1. Demo user (+919999999999)
        digest = phone_hash("+919999999999", cfg)
        user = await session.scalar(select(User).where(User.phone_hash == digest))
        if user is None:
            taken = await session.get(User, "u_demo") is not None
            uid = new_user_id() if taken else "u_demo"
            session.add(User(id=uid, phone_hash=digest, language="en"))
            session.add(UserPreferences(user_id=uid))

        sample = _load_sample_data_module()

        # 2. Gazetteer (Pune CSV + Mumbai & Nashik landmarks from travel-agent)
        gaz_count = int(await session.scalar(select(func.count()).select_from(GazetteerEntry)) or 0)
        if gaz_count == 0:
            seen_keys: set[tuple[str, str]] = set()
            if GAZETTEER_SEED.is_file():
                with GAZETTEER_SEED.open("r", encoding="utf-8") as f:
                    lines = [ln for ln in f if ln.strip() and not ln.lstrip().startswith("#")]
                for row in csv.DictReader(lines):
                    city = row["city"].strip().lower()
                    name_en = row["name_en"].strip()
                    aliases = [
                        a.strip() for a in (row.get("aliases") or "").split("|") if a.strip()
                    ]
                    seen_keys.add((city, name_en.lower()))
                    session.add(
                        GazetteerEntry(
                            city=city,
                            name_en=name_en,
                            name_hi=(row.get("name_hi") or "").strip() or None,
                            name_mr=(row.get("name_mr") or "").strip() or None,
                            aliases=aliases,
                            kind=row["kind"].strip().lower(),
                            geom=format_wkt_point(float(row["lat"]), float(row["lon"])),
                        )
                    )
            if sample is not None:
                for lm in getattr(sample, "LANDMARKS", ()):
                    key = (lm.city.lower(), lm.name.lower())
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    session.add(
                        GazetteerEntry(
                            city=lm.city.lower(),
                            name_en=lm.name,
                            name_hi=None,
                            name_mr=None,
                            aliases=list(lm.aliases),
                            kind="landmark",
                            geom=format_wkt_point(float(lm.lat), float(lm.lon)),
                        )
                    )

        # 3. Stops, Routes, and Headways across Pune, Mumbai, and Nashik
        stop_count = int(await session.scalar(select(func.count()).select_from(Stop)) or 0)
        if stop_count == 0 and sample is not None:
            for stop in getattr(sample, "STOPS", {}).values():
                stop_type = (
                    "metro"
                    if "metro" in stop.modes
                    else ("rail" if "train" in stop.modes else "bus")
                )
                session.add(
                    Stop(
                        stop_id=stop.stop_id,
                        city=stop.city,
                        name=stop.name,
                        name_hi=None,
                        name_mr=None,
                        geom=format_wkt_point(float(stop.lat), float(stop.lon)),
                        stop_type=stop_type,
                    )
                )
            added_routes: set[str] = set()
            for svc in getattr(sample, "SIMULATED_SERVICES", ()):
                if svc.route_id not in added_routes:
                    added_routes.add(svc.route_id)
                    short = svc.route_id.split(":", 1)[1]
                    session.add(
                        Route(
                            route_id=svc.route_id,
                            city=svc.city,
                            short_name=short,
                            mode=svc.mode,
                            bus_type="standard" if svc.mode == "bus" else None,
                        )
                    )
                if svc.mode == "bus":
                    for day_type in ("weekday", "saturday", "sunday"):
                        gap_mult = (
                            1.2
                            if day_type == "sunday"
                            else (1.1 if day_type == "saturday" else 1.0)
                        )
                        for hour in range(5, 23):
                            session.add(
                                Headway(
                                    route_id=svc.route_id,
                                    stop_id=svc.from_stop_id,
                                    hour=hour,
                                    day_type=day_type,
                                    median_gap_min=round(svc.headway_min * gap_mult, 1),
                                )
                            )

        await session.commit()
    log.info("SQLite database initialized and seeded cleanly")
