"""SQLAlchemy models for every table in Backend Guide section 5.

Privacy rules baked in: users keeps only phone_hash; crowd_feedback and route_choices carry no
user id (they become the ML person's datasets D10 and D16). Geometry columns are PostGIS points in
WGS84 (SRID 4326); their GiST indexes are created explicitly in the migration, so spatial_index is
off here to stop GeoAlchemy2 creating a second one.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.data.sqlite_compat import FlexGeometry, FlexJSONB, FlexTextArray, TZDateTime

CROWD_FEEDBACK_LEVELS = ("Empty", "Seats", "Standing", "Packed")
NIGHT_MODES = ("auto", "on", "off")
POINT = FlexGeometry(geometry_type="POINT", srid=4326)
LINESTRING = FlexGeometry(geometry_type="LINESTRING", srid=4326)


def _now() -> Any:
    return func.now()


class Base(DeclarativeBase):
    type_annotation_map = {
        dict[str, Any]: FlexJSONB,
        list[str]: FlexTextArray,
        datetime: TZDateTime,
    }


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        TZDateTime, server_default=_now(), nullable=False
    )


# --------------------------------------------------------------------------- users


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # u_...
    phone_hash: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    language: Mapped[str] = mapped_column(String(2), nullable=False, server_default="en")


class UserPreferences(Base):
    __tablename__ = "user_preferences"

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    weights: Mapped[dict[str, Any] | None] = mapped_column(FlexJSONB)
    max_walk_m: Mapped[int] = mapped_column(Integer, nullable=False, server_default="800")
    night_mode: Mapped[str] = mapped_column(String(4), nullable=False, server_default="auto")
    voice_replies: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    updated_at: Mapped[datetime] = mapped_column(
        TZDateTime, server_default=_now(), onupdate=_now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(f"night_mode in {NIGHT_MODES!r}".replace("[", "(").replace("]", ")")),
    )


class DeviceToken(Base):
    """The user's phone for FCM push (Agent 9 alerts). One device per user; replaced on login."""

    __tablename__ = "device_tokens"

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    token: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        TZDateTime, server_default=_now(), onupdate=_now(), nullable=False
    )


# --------------------------------------------------------------------------- plans and bookings


class PlanRequest(TimestampMixin, Base):
    __tablename__ = "plan_requests"

    request_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    input_type: Mapped[str] = mapped_column(String(8), nullable=False)  # text | voice | form
    language: Mapped[str | None] = mapped_column(String(2))
    parsed_request: Mapped[dict[str, Any] | None] = mapped_column(FlexJSONB)
    status: Mapped[str] = mapped_column(String(8), nullable=False)  # ok | clarify | error
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    warnings: Mapped[list[str]] = mapped_column(FlexTextArray, nullable=False, default=list)

    __table_args__ = (Index("ix_plan_requests_user_created", "user_id", "created_at"),)


class PlanResult(Base):
    __tablename__ = "plan_results"

    request_id: Mapped[str] = mapped_column(
        ForeignKey("plan_requests.request_id", ondelete="CASCADE"), primary_key=True
    )
    response: Mapped[dict[str, Any]] = mapped_column(FlexJSONB, nullable=False)
    # {journey_id: Journey}
    journeys: Mapped[dict[str, Any]] = mapped_column(FlexJSONB, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(TZDateTime, nullable=False)

    __table_args__ = (Index("ix_plan_results_expires", "expires_at"),)


class Booking(TimestampMixin, Base):
    __tablename__ = "bookings"

    booking_id: Mapped[str] = mapped_column(String(32), primary_key=True)  # b_...
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    request_id: Mapped[str] = mapped_column(String(64), nullable=False)
    journey_id: Mapped[str] = mapped_column(String(64), nullable=False)
    passengers: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    total_cost_inr: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    qr_payload: Mapped[str] = mapped_column(Text, nullable=False)
    valid_from: Mapped[datetime] = mapped_column(TZDateTime, nullable=False)
    valid_to: Mapped[datetime] = mapped_column(TZDateTime, nullable=False)
    # the booked Journey (display fields included), copied from plan_results, which expire after
    # 24 h: trip history and GET /v1/bookings/{id} still show it later (migration 0004)
    journey: Mapped[dict[str, Any] | None] = mapped_column(FlexJSONB)

    __table_args__ = (Index("ix_bookings_user_created", "user_id", "created_at"),)


class RouteChoice(TimestampMixin, Base):
    """Which route users pick. No user id: anonymised ranker data (D16)."""

    __tablename__ = "route_choices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(String(64), nullable=False)
    chosen_journey_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rank_position: Mapped[int] = mapped_column(Integer, nullable=False)
    weights: Mapped[dict[str, Any] | None] = mapped_column(FlexJSONB)


# --------------------------------------------------------------------------- feedback and alerts


class CrowdFeedback(TimestampMixin, Base):
    """Crowd taps. NO user id by design: this is the ML person's main crowd training data (D10)."""

    __tablename__ = "crowd_feedback"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    city: Mapped[str] = mapped_column(String(8), nullable=False)
    route_id: Mapped[str] = mapped_column(String(64), nullable=False)
    stop_id: Mapped[str] = mapped_column(String(64), nullable=False)
    time: Mapped[datetime] = mapped_column(TZDateTime, nullable=False)
    crowd: Mapped[str] = mapped_column(String(8), nullable=False)
    could_board: Mapped[bool] = mapped_column(Boolean, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "crowd in ('Empty', 'Seats', 'Standing', 'Packed')", name="ck_crowd_feedback_crowd"
        ),
        Index("ix_crowd_feedback_route_stop_time", "route_id", "stop_id", "time"),
        Index("ix_crowd_feedback_created", "created_at"),
    )


class TripRating(TimestampMixin, Base):
    __tablename__ = "trip_ratings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    booking_id: Mapped[str] = mapped_column(
        ForeignKey("bookings.booking_id", ondelete="CASCADE"), nullable=False
    )
    stars: Mapped[int] = mapped_column(SmallInteger, nullable=False)

    __table_args__ = (CheckConstraint("stars between 1 and 5", name="ck_trip_ratings_stars"),)


class Alert(TimestampMixin, Base):
    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    booking_id: Mapped[str] = mapped_column(
        ForeignKey("bookings.booking_id", ondelete="CASCADE"), nullable=False
    )
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    suggested_action: Mapped[str | None] = mapped_column(String(32))
    read: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")

    __table_args__ = (Index("ix_alerts_booking_read", "booking_id", "read"),)


class ModelCallLog(TimestampMixin, Base):
    __tablename__ = "model_call_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_id: Mapped[str | None] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(16), nullable=False)
    model_version: Mapped[str | None] = mapped_column(String(64))
    used_stub: Mapped[bool] = mapped_column(Boolean, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    error: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (Index("ix_model_call_log_model_created", "model", "created_at"),)


# --------------------------------------------------------------------------- transit reference data


class Stop(Base):
    __tablename__ = "stops"

    stop_id: Mapped[str] = mapped_column(String(64), primary_key=True)  # PUN:S_2231
    city: Mapped[str] = mapped_column(String(8), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    name_hi: Mapped[str | None] = mapped_column(Text)
    name_mr: Mapped[str | None] = mapped_column(Text)
    geom: Mapped[Any] = mapped_column(POINT, nullable=False)
    stop_type: Mapped[str] = mapped_column(String(16), nullable=False, server_default="other")

    __table_args__ = (Index("ix_stops_city", "city"),)


class Route(Base):
    __tablename__ = "routes"

    route_id: Mapped[str] = mapped_column(String(64), primary_key=True)  # PUN:125
    city: Mapped[str] = mapped_column(String(8), nullable=False)
    short_name: Mapped[str] = mapped_column(Text, nullable=False)
    mode: Mapped[str] = mapped_column(String(8), nullable=False)  # bus | metro | train
    bus_type: Mapped[str | None] = mapped_column(String(16))

    __table_args__ = (Index("ix_routes_city", "city"),)


class Headway(Base):
    """Median gap between buses per route, stop, hour and day type (feeds prev/next_bus_gap_min)."""

    __tablename__ = "headways"

    route_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    stop_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    hour: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    day_type: Mapped[str] = mapped_column(String(8), primary_key=True)  # weekday|saturday|sunday
    median_gap_min: Mapped[Decimal] = mapped_column(Numeric(6, 1), nullable=False)

    __table_args__ = (CheckConstraint("hour between 0 and 23", name="ck_headways_hour"),)


class GazetteerEntry(Base):
    """Landmarks and local names (D5). Trigram indexes on the names live in the migration."""

    __tablename__ = "gazetteer"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    city: Mapped[str] = mapped_column(String(8), nullable=False)
    name_en: Mapped[str] = mapped_column(Text, nullable=False)
    name_hi: Mapped[str | None] = mapped_column(Text)
    name_mr: Mapped[str | None] = mapped_column(Text)
    aliases: Mapped[list[str]] = mapped_column(FlexTextArray, nullable=False, default=list)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # college, it_park, temple ...
    geom: Mapped[Any] = mapped_column(POINT, nullable=False)

    __table_args__ = (
        Index("ix_gazetteer_city", "city"),
        # pg_trgm: fuzzy search in all three languages; aliases get a plain GIN array index.
        Index(
            "ix_gazetteer_name_en_trgm",
            "name_en",
            postgresql_using="gin",
            postgresql_ops={"name_en": "gin_trgm_ops"},
        ),
        Index(
            "ix_gazetteer_name_hi_trgm",
            "name_hi",
            postgresql_using="gin",
            postgresql_ops={"name_hi": "gin_trgm_ops"},
        ),
        Index(
            "ix_gazetteer_name_mr_trgm",
            "name_mr",
            postgresql_using="gin",
            postgresql_ops={"name_mr": "gin_trgm_ops"},
        ),
        Index("ix_gazetteer_aliases", "aliases", postgresql_using="gin"),
    )


class AutoStand(Base):
    __tablename__ = "auto_stands"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    city: Mapped[str] = mapped_column(String(8), nullable=False)
    name: Mapped[str | None] = mapped_column(Text)
    geom: Mapped[Any] = mapped_column(POINT, nullable=False)


class FareRule(Base):
    __tablename__ = "fare_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    city: Mapped[str] = mapped_column(String(8), nullable=False)
    mode: Mapped[str] = mapped_column(String(8), nullable=False)
    base_fare: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    per_km: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    night_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, server_default="0")
    min_fare: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    # the fare stub's tariff fields (migration 0002): km covered by base_fare, and a fare cap
    included_km: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    max_fare: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)

    __table_args__ = (
        UniqueConstraint("city", "mode", "effective_date", name="uq_fare_rules_city_mode_date"),
    )


class OsmWalkway(Base):
    """OSM ways with their tags, read by last_mile/accessibility.py (migration 0003); empty until
    a loader for the OSM extract exists."""

    __tablename__ = "osm_walkways"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    osm_id: Mapped[int | None] = mapped_column(BigInteger)
    tags: Mapped[dict[str, Any]] = mapped_column(FlexJSONB, nullable=False, default=dict)
    geom: Mapped[Any] = mapped_column(LINESTRING, nullable=False)

    __table_args__ = (Index("ix_osm_walkways_osm_id", "osm_id"),)


class HolidayEvent(Base):
    __tablename__ = "holidays_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    city: Mapped[str | None] = mapped_column(String(8))  # null = whole state
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # holiday | event
    name: Mapped[str] = mapped_column(Text, nullable=False)
    event_flag: Mapped[str] = mapped_column(String(32), nullable=False, server_default="none")

    __table_args__ = (Index("ix_holidays_events_city_date", "city", "date"),)
