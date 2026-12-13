"""Flight watchlist and price-history read APIs."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.schemas import FlightSnapshotOut, TrackedFlightOut
from app.db.database import get_db
from app.db.models import FlightPriceSnapshot, TrackedFlight

router = APIRouter(prefix="/api/v1/flights", tags=["flights"])


@router.get("/tracked", response_model=list[TrackedFlightOut])
async def list_tracked_flights(
    active_only: bool = Query(default=True),
    db: AsyncSession = Depends(get_db),
) -> list[TrackedFlight]:
    """List flight searches registered for daily price tracking."""
    stmt = select(TrackedFlight).order_by(TrackedFlight.id.desc())
    if active_only:
        stmt = stmt.where(TrackedFlight.is_active.is_(True))
    result = await db.execute(stmt)
    return list(result.scalars().all())


@router.get("/{tracked_id}/history", response_model=list[FlightSnapshotOut])
async def flight_price_history(
    tracked_id: int,
    db: AsyncSession = Depends(get_db),
) -> list[FlightPriceSnapshot]:
    """Return daily price snapshots for a tracked flight search."""
    tracked = await db.get(TrackedFlight, tracked_id)
    if tracked is None:
        raise HTTPException(status_code=404, detail="Tracked flight not found")

    result = await db.execute(
        select(FlightPriceSnapshot)
        .where(FlightPriceSnapshot.tracked_flight_id == tracked_id)
        .order_by(
            FlightPriceSnapshot.captured_on.asc(),
            FlightPriceSnapshot.price.asc(),
        )
    )
    return list(result.scalars().all())
