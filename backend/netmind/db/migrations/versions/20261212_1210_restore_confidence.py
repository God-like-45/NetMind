"""Restore incidents.confidence.

The phase 5 migration dropped this column, but the telemetry worker and the incident
worker both still write it. Without it the telemetry worker raises TypeError when it tries
to save an incident.

Revision ID: e5b2c7d9143a
Revises: b7c1e5d9a2f4
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e5b2c7d9143a"
down_revision = "b7c1e5d9a2f4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("incidents", sa.Column("confidence", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("incidents", "confidence")
