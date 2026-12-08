"""osm_walkways: the OSM ways with tags that the accessibility check reads (B3).

app/agents/last_mile/accessibility.py looks up the ways within 25 m of each walk and reads
highway, surface, sidewalk, kerb, wheelchair, step_count from `tags`. The table is created empty;
a loader for the OSM extract (routing/pune.osm.pbf) comes later. Until then every walk stays
"unknown", exactly as before, but the query path is live.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geometry
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "osm_walkways",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("osm_id", sa.BigInteger, nullable=True),  # the OSM way id, for re-loads
        sa.Column("tags", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column(
            "geom",
            Geometry(geometry_type="LINESTRING", srid=4326, spatial_index=False),
            nullable=False,
        ),
    )
    op.create_index("ix_osm_walkways_geom", "osm_walkways", ["geom"], postgresql_using="gist")
    op.create_index("ix_osm_walkways_osm_id", "osm_walkways", ["osm_id"])


def downgrade() -> None:
    op.drop_index("ix_osm_walkways_osm_id", table_name="osm_walkways")
    op.drop_index("ix_osm_walkways_geom", table_name="osm_walkways")
    op.drop_table("osm_walkways")
