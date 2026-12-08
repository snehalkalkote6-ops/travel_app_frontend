"""bookings.journey: a copy of the booked journey (Agent 8).

plan_results keep a plan's journeys for 24 h only, but a booking stays in the user's trip history
(GET /v1/bookings) and its ticket screen shows the journey (GET /v1/bookings/{id}). The booking
therefore keeps its own copy. Nullable: rows from before this migration have none.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("bookings", sa.Column("journey", postgresql.JSONB, nullable=True))


def downgrade() -> None:
    op.drop_column("bookings", "journey")
