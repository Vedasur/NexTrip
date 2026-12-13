"""ORM models for flight watchlist and price history."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base


class TrackedFlight(Base):
    """A flight search the Flight Scout should keep tracking daily."""

    __tablename__ = "tracked_flights"
    __table_args__ = (
        UniqueConstraint(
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

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    thread_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    origin: Mapped[str] = mapped_column(String(8), nullable=False)
    destination: Mapped[str] = mapped_column(String(8), nullable=False)
    depart_date: Mapped[date] = mapped_column(Date, nullable=False)
    return_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    trip_type: Mapped[str] = mapped_column(String(32), nullable=False, default="one-way")
    seat: Mapped[str] = mapped_column(String(32), nullable=False, default="economy")
    adults: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    children: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_stops: Mapped[int | None] = mapped_column(Integer, nullable=True)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_scouted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    snapshots: Mapped[list[FlightPriceSnapshot]] = relationship(
        back_populates="tracked_flight",
        cascade="all, delete-orphan",
    )


class FlightPriceSnapshot(Base):
    """One captured price observation for a tracked flight search."""

    __tablename__ = "flight_price_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "tracked_flight_id",
            "captured_on",
            "airline",
            "departure_time",
            name="uq_flight_snapshot_day",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tracked_flight_id: Mapped[int] = mapped_column(
        ForeignKey("tracked_flights.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    captured_on: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    airline: Mapped[str] = mapped_column(String(128), nullable=False, default="unknown")
    price: Mapped[float] = mapped_column(Float, nullable=False)
    duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stops: Mapped[int | None] = mapped_column(Integer, nullable=True)
    departure_time: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    arrival_time: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_best: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    raw: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    tracked_flight: Mapped[TrackedFlight] = relationship(back_populates="snapshots")
