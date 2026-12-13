"""Daily flight price capture service."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from loguru import logger
from sqlalchemy.dialects.postgresql import insert

from app.db.database import get_session_factory
from app.db.models import FlightPriceSnapshot, TrackedFlight
from app.tools.flights import list_active_tracked_flights, search_flights_raw


async def _save_snapshots(
    tracked: TrackedFlight,
    options: list[dict[str, Any]],
    captured_on: date,
) -> int:
    """Upsert today's snapshots for a tracked search. Returns rows touched."""
    if not options:
        return 0

    best_price = min(o["price"] for o in options if o.get("price") is not None)
    rows: list[dict[str, Any]] = []
    for option in options:
        price = option.get("price")
        if price is None:
            continue
        rows.append(
            {
                "tracked_flight_id": tracked.id,
                "captured_on": captured_on,
                "airline": option.get("airline") or "unknown",
                "price": float(price),
                "duration_minutes": option.get("duration_minutes"),
                "stops": option.get("stops"),
                "departure_time": option.get("departure_time") or "",
                "arrival_time": option.get("arrival_time"),
                "is_best": float(price) == float(best_price),
                "raw": option,
            }
        )

    if not rows:
        return 0

    factory = get_session_factory()
    async with factory() as session:
        stmt = insert(FlightPriceSnapshot).values(rows)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_flight_snapshot_day",
            set_={
                "price": stmt.excluded.price,
                "duration_minutes": stmt.excluded.duration_minutes,
                "stops": stmt.excluded.stops,
                "arrival_time": stmt.excluded.arrival_time,
                "is_best": stmt.excluded.is_best,
                "raw": stmt.excluded.raw,
            },
        )
        await session.execute(stmt)

        tracked_row = await session.get(TrackedFlight, tracked.id)
        if tracked_row is not None:
            tracked_row.last_scouted_at = datetime.now(timezone.utc)
        await session.commit()
    return len(rows)


async def scout_one(tracked: TrackedFlight) -> int:
    """Scout a single tracked flight and persist snapshots."""
    return_date = (
        tracked.return_date.isoformat() if tracked.return_date is not None else None
    )
    trip_type = tracked.trip_type if tracked.trip_type in {"one-way", "round-trip"} else (
        "round-trip" if return_date else "one-way"
    )
    seat = tracked.seat if tracked.seat in {
        "economy",
        "premium-economy",
        "business",
        "first",
    } else "economy"

    try:
        options = search_flights_raw(
            origin=tracked.origin,
            destination=tracked.destination,
            depart_date=tracked.depart_date.isoformat(),
            return_date=return_date,
            trip_type=trip_type,  # type: ignore[arg-type]
            seat=seat,  # type: ignore[arg-type]
            adults=tracked.adults,
            children=tracked.children,
            max_stops=tracked.max_stops,
            currency=tracked.currency,
        )
    except Exception:
        logger.exception(
            "Daily scout failed for tracked_flight_id={} {}->{}",
            tracked.id,
            tracked.origin,
            tracked.destination,
        )
        return 0

    count = await _save_snapshots(tracked, options, captured_on=date.today())
    logger.info(
        "Stored {} snapshots for tracked_flight_id={} ({} options found)",
        count,
        tracked.id,
        len(options),
    )
    return count


async def run_daily_price_scout() -> dict[str, int]:
    """Iterate active watchlist rows and capture today's prices."""
    tracked_flights = await list_active_tracked_flights()
    logger.info("Daily price scout starting for {} routes", len(tracked_flights))
    total_snapshots = 0
    successes = 0
    for tracked in tracked_flights:
        written = await scout_one(tracked)
        if written:
            successes += 1
            total_snapshots += written
    summary = {
        "routes": len(tracked_flights),
        "routes_with_data": successes,
        "snapshots": total_snapshots,
    }
    logger.info("Daily price scout finished: {}", summary)
    return summary
