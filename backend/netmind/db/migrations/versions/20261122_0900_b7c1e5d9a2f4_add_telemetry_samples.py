"""add telemetry_samples

Persists every metric observation so device metrics and drift are computed from recorded
history instead of the latest incident.

Revision ID: b7c1e5d9a2f4
Revises: a4f2ac7265b3
Create Date: 2026-11-22 09:00:00

Production note: on PostgreSQL this table should be converted to a TimescaleDB hypertable
(`SELECT create_hypertable('telemetry_samples', 'timestamp')`) with a retention policy.
That is intentionally not done here because the local image is plain postgres:16-alpine.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b7c1e5d9a2f4"
down_revision: Union[str, None] = "a4f2ac7265b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "telemetry_samples",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("device_id", sa.String(length=128), nullable=False),
        sa.Column("interface_id", sa.String(length=128), nullable=True),
        sa.Column("metric_name", sa.String(length=64), nullable=False),
        sa.Column("metric_value", sa.Float(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index("ix_telemetry_samples_timestamp", "telemetry_samples", ["timestamp"])
    op.create_index("ix_telemetry_samples_device_id", "telemetry_samples", ["device_id"])
    op.create_index("ix_telemetry_samples_metric_name", "telemetry_samples", ["metric_name"])
    op.create_index(
        "ix_telemetry_device_metric_time",
        "telemetry_samples",
        ["device_id", "metric_name", "timestamp"],
    )


def downgrade() -> None:
    op.drop_index("ix_telemetry_device_metric_time", table_name="telemetry_samples")
    op.drop_index("ix_telemetry_samples_metric_name", table_name="telemetry_samples")
    op.drop_index("ix_telemetry_samples_device_id", table_name="telemetry_samples")
    op.drop_index("ix_telemetry_samples_timestamp", table_name="telemetry_samples")
    op.drop_table("telemetry_samples")
