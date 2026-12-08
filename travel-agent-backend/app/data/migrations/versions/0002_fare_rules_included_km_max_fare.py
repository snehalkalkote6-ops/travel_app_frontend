"""fare_rules: included_km and max_fare, the two fields the fare stub's tariffs use (C5).

included_km   kilometres covered by base_fare before per_km applies (auto: 1.5 km); NULL = 0
max_fare      cap on the fare (metro: Rs 35); NULL = no cap

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("fare_rules", sa.Column("included_km", sa.Numeric(6, 2), nullable=True))
    op.add_column("fare_rules", sa.Column("max_fare", sa.Numeric(8, 2), nullable=True))


def downgrade() -> None:
    op.drop_column("fare_rules", "max_fare")
    op.drop_column("fare_rules", "included_km")
