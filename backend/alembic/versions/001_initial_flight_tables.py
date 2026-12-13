"""initial flight tracking tables

Revision ID: 001
Revises:
Create Date: 2026-03-29

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "001"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "tracked_flights",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("thread_id", sa.String(length=128), nullable=True),
        sa.Column("origin", sa.String(length=8), nullable=False),
        sa.Column("destination", sa.String(length=8), nullable=False),
        sa.Column("depart_date", sa.Date(), nullable=False),
        sa.Column("return_date", sa.Date(), nullable=True),
        sa.Column("trip_type", sa.String(length=32), nullable=False),
        sa.Column("seat", sa.String(length=32), nullable=False),
        sa.Column("adults", sa.Integer(), nullable=False),
        sa.Column("children", sa.Integer(), nullable=False),
        sa.Column("max_stops", sa.Integer(), nullable=True),
        sa.Column("currency", sa.String(length=8), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("last_scouted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "origin",
            "destination",
            "depart_date",
            "return_date",
            "trip_type",
            "seat",
            "adults",
            "children",
            "max_stops",
            "currency",
            name="uq_tracked_flight_search",
        ),
    )
    op.create_index(
        op.f("ix_tracked_flights_thread_id"),
        "tracked_flights",
        ["thread_id"],
        unique=False,
    )

    op.create_table(
        "flight_price_snapshots",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tracked_flight_id", sa.Integer(), nullable=False),
        sa.Column("captured_on", sa.Date(), nullable=False),
        sa.Column("airline", sa.String(length=128), nullable=False),
        sa.Column("price", sa.Float(), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=True),
        sa.Column("stops", sa.Integer(), nullable=True),
        sa.Column("departure_time", sa.String(length=64), nullable=False),
        sa.Column("arrival_time", sa.String(length=64), nullable=True),
        sa.Column("is_best", sa.Boolean(), nullable=False),
        sa.Column("raw", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["tracked_flight_id"],
            ["tracked_flights.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tracked_flight_id",
            "captured_on",
            "airline",
            "departure_time",
            name="uq_flight_snapshot_day",
        ),
    )
    op.create_index(
        op.f("ix_flight_price_snapshots_tracked_flight_id"),
        "flight_price_snapshots",
        ["tracked_flight_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_flight_price_snapshots_captured_on"),
        "flight_price_snapshots",
        ["captured_on"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_flight_price_snapshots_captured_on"),
        table_name="flight_price_snapshots",
    )
    op.drop_index(
        op.f("ix_flight_price_snapshots_tracked_flight_id"),
        table_name="flight_price_snapshots",
    )
    op.drop_table("flight_price_snapshots")
    op.drop_index(op.f("ix_tracked_flights_thread_id"), table_name="tracked_flights")
    op.drop_table("tracked_flights")
