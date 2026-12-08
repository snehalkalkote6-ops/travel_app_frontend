"""Initial schema: extensions, every section 5 table, spatial and trigram indexes.

Revision ID: 0001
Revises:
Create Date: 2026-11-13
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geometry
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _point() -> Geometry:
    return Geometry(geometry_type="POINT", srid=4326, spatial_index=False)


def _ts() -> sa.DateTime:
    return sa.DateTime(timezone=True)


def _created_at() -> sa.Column[datetime]:
    return sa.Column("created_at", _ts(), server_default=sa.text("now()"), nullable=False)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    # --- users ---------------------------------------------------------------------------
    op.create_table(
        "users",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("phone_hash", sa.String(128), nullable=False, unique=True),
        sa.Column("language", sa.String(2), nullable=False, server_default="en"),
        _created_at(),
    )
    op.create_table(
        "user_preferences",
        sa.Column(
            "user_id",
            sa.String(32),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("weights", postgresql.JSONB),
        sa.Column("max_walk_m", sa.Integer, nullable=False, server_default="800"),
        sa.Column("night_mode", sa.String(4), nullable=False, server_default="auto"),
        sa.Column("voice_replies", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("updated_at", _ts(), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("night_mode in ('auto', 'on', 'off')", name="ck_user_preferences_night"),
    )

    # --- plans and bookings --------------------------------------------------------------
    op.create_table(
        "plan_requests",
        sa.Column("request_id", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(32), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("input_type", sa.String(8), nullable=False),
        sa.Column("language", sa.String(2)),
        sa.Column("parsed_request", postgresql.JSONB),
        sa.Column("status", sa.String(8), nullable=False),
        sa.Column("latency_ms", sa.Integer),
        sa.Column("warnings", postgresql.ARRAY(sa.Text), nullable=False, server_default="{}"),
        _created_at(),
    )
    op.create_index("ix_plan_requests_user_created", "plan_requests", ["user_id", "created_at"])
    op.create_table(
        "plan_results",
        sa.Column(
            "request_id",
            sa.String(64),
            sa.ForeignKey("plan_requests.request_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("response", postgresql.JSONB, nullable=False),
        sa.Column("journeys", postgresql.JSONB, nullable=False),
        sa.Column("expires_at", _ts(), nullable=False),
    )
    op.create_index("ix_plan_results_expires", "plan_results", ["expires_at"])
    op.create_table(
        "bookings",
        sa.Column("booking_id", sa.String(32), primary_key=True),
        sa.Column("user_id", sa.String(32), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("request_id", sa.String(64), nullable=False),
        sa.Column("journey_id", sa.String(64), nullable=False),
        sa.Column("passengers", sa.Integer, nullable=False, server_default="1"),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("is_demo", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("total_cost_inr", sa.Numeric(10, 2), nullable=False),
        sa.Column("qr_payload", sa.Text, nullable=False),
        sa.Column("valid_from", _ts(), nullable=False),
        sa.Column("valid_to", _ts(), nullable=False),
        _created_at(),
    )
    op.create_index("ix_bookings_user_created", "bookings", ["user_id", "created_at"])
    op.create_table(
        "route_choices",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("request_id", sa.String(64), nullable=False),
        sa.Column("chosen_journey_id", sa.String(64), nullable=False),
        sa.Column("rank_position", sa.Integer, nullable=False),
        sa.Column("weights", postgresql.JSONB),
        _created_at(),
    )

    # --- feedback, ratings, alerts, model log --------------------------------------------
    op.create_table(
        "crowd_feedback",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("city", sa.String(8), nullable=False),
        sa.Column("route_id", sa.String(64), nullable=False),
        sa.Column("stop_id", sa.String(64), nullable=False),
        sa.Column("time", _ts(), nullable=False),
        sa.Column("crowd", sa.String(8), nullable=False),
        sa.Column("could_board", sa.Boolean, nullable=False),
        _created_at(),
        sa.CheckConstraint(
            "crowd in ('Empty', 'Seats', 'Standing', 'Packed')", name="ck_crowd_feedback_crowd"
        ),
    )
    op.create_index(
        "ix_crowd_feedback_route_stop_time", "crowd_feedback", ["route_id", "stop_id", "time"]
    )
    op.create_index("ix_crowd_feedback_created", "crowd_feedback", ["created_at"])
    op.create_table(
        "trip_ratings",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column(
            "booking_id",
            sa.String(32),
            sa.ForeignKey("bookings.booking_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("stars", sa.SmallInteger, nullable=False),
        _created_at(),
        sa.CheckConstraint("stars between 1 and 5", name="ck_trip_ratings_stars"),
    )
    op.create_table(
        "alerts",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column(
            "booking_id",
            sa.String(32),
            sa.ForeignKey("bookings.booking_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("message", sa.Text, nullable=False),
        sa.Column("suggested_action", sa.String(32)),
        sa.Column("read", sa.Boolean, nullable=False, server_default="false"),
        _created_at(),
    )
    op.create_index("ix_alerts_booking_read", "alerts", ["booking_id", "read"])
    op.create_table(
        "model_call_log",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("request_id", sa.String(64)),
        sa.Column("model", sa.String(16), nullable=False),
        sa.Column("model_version", sa.String(64)),
        sa.Column("used_stub", sa.Boolean, nullable=False),
        sa.Column("latency_ms", sa.Integer, nullable=False),
        sa.Column("error", sa.Text),
        _created_at(),
    )
    op.create_index("ix_model_call_log_model_created", "model_call_log", ["model", "created_at"])

    # --- transit reference data ----------------------------------------------------------
    op.create_table(
        "stops",
        sa.Column("stop_id", sa.String(64), primary_key=True),
        sa.Column("city", sa.String(8), nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("name_hi", sa.Text),
        sa.Column("name_mr", sa.Text),
        sa.Column("geom", _point(), nullable=False),
        sa.Column("stop_type", sa.String(16), nullable=False, server_default="other"),
    )
    op.create_index("ix_stops_city", "stops", ["city"])
    op.create_index("ix_stops_geom", "stops", ["geom"], postgresql_using="gist")
    op.create_table(
        "routes",
        sa.Column("route_id", sa.String(64), primary_key=True),
        sa.Column("city", sa.String(8), nullable=False),
        sa.Column("short_name", sa.Text, nullable=False),
        sa.Column("mode", sa.String(8), nullable=False),
        sa.Column("bus_type", sa.String(16)),
    )
    op.create_index("ix_routes_city", "routes", ["city"])
    op.create_table(
        "headways",
        sa.Column("route_id", sa.String(64), primary_key=True),
        sa.Column("stop_id", sa.String(64), primary_key=True),
        sa.Column("hour", sa.SmallInteger, primary_key=True),
        sa.Column("day_type", sa.String(8), primary_key=True),
        sa.Column("median_gap_min", sa.Numeric(6, 1), nullable=False),
        sa.CheckConstraint("hour between 0 and 23", name="ck_headways_hour"),
    )
    op.create_table(
        "gazetteer",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("city", sa.String(8), nullable=False),
        sa.Column("name_en", sa.Text, nullable=False),
        sa.Column("name_hi", sa.Text),
        sa.Column("name_mr", sa.Text),
        sa.Column("aliases", postgresql.ARRAY(sa.Text), nullable=False, server_default="{}"),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("geom", _point(), nullable=False),
    )
    op.create_index("ix_gazetteer_city", "gazetteer", ["city"])
    op.create_index("ix_gazetteer_geom", "gazetteer", ["geom"], postgresql_using="gist")
    # Trigram indexes for fuzzy landmark search in all three languages plus aliases.
    for col in ("name_en", "name_hi", "name_mr"):
        op.execute(
            f"CREATE INDEX ix_gazetteer_{col}_trgm ON gazetteer USING gin ({col} gin_trgm_ops)"
        )
    # array_to_string is not IMMUTABLE, so aliases get a plain GIN array index (exact alias match);
    # fuzzy matching unnests aliases and uses the name trigram indexes.
    op.create_index("ix_gazetteer_aliases", "gazetteer", ["aliases"], postgresql_using="gin")
    op.create_table(
        "auto_stands",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("city", sa.String(8), nullable=False),
        sa.Column("name", sa.Text),
        sa.Column("geom", _point(), nullable=False),
    )
    op.create_index("ix_auto_stands_geom", "auto_stands", ["geom"], postgresql_using="gist")
    op.create_table(
        "fare_rules",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("city", sa.String(8), nullable=False),
        sa.Column("mode", sa.String(8), nullable=False),
        sa.Column("base_fare", sa.Numeric(8, 2), nullable=False),
        sa.Column("per_km", sa.Numeric(8, 2), nullable=False),
        sa.Column("night_pct", sa.Numeric(5, 2), nullable=False, server_default="0"),
        sa.Column("min_fare", sa.Numeric(8, 2), nullable=False),
        sa.Column("effective_date", sa.Date, nullable=False),
        sa.UniqueConstraint("city", "mode", "effective_date", name="uq_fare_rules_city_mode_date"),
    )
    op.create_table(
        "holidays_events",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("date", sa.Date, nullable=False),
        sa.Column("city", sa.String(8)),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("event_flag", sa.String(32), nullable=False, server_default="none"),
    )
    op.create_index("ix_holidays_events_city_date", "holidays_events", ["city", "date"])


def downgrade() -> None:
    for table in (
        "holidays_events",
        "fare_rules",
        "auto_stands",
        "gazetteer",
        "headways",
        "routes",
        "stops",
        "model_call_log",
        "alerts",
        "trip_ratings",
        "crowd_feedback",
        "route_choices",
        "bookings",
        "plan_results",
        "plan_requests",
        "user_preferences",
        "users",
    ):
        op.drop_table(table)
    # Extensions stay: other databases on the server may share them.
