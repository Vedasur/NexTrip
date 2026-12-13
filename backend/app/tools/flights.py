"""Flight Scout tools — fast-flights search + watchlist upsert."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Literal

from langchain_core.tools import tool
from loguru import logger
from sqlalchemy import select

from app.core.config import get_settings
from app.db.database import get_session_factory
from app.db.models import TrackedFlight


def _build_integration() -> Any | None:
    settings = get_settings()
    mode = settings.flight_scraper_integration
    if mode == "none":
        return None
    if mode == "brightdata":
        from fast_flights.integrations import BrightData

        if not settings.brightdata_zone:
            raise ValueError("BRIGHTDATA_ZONE is required when using brightdata")
        return BrightData(zone=settings.brightdata_zone)
    if mode == "searchapi":
        from fast_flights.integrations import SearchApi

        return SearchApi()
    return None


def _serialize_flight(item: Any) -> dict[str, Any]:
    first_leg = item.flights[0] if item.flights else None
    last_leg = item.flights[-1] if item.flights else None

    def _fmt_dt(value: Any) -> str | None:
        if value is None:
            return None
        d = value.date
        t = value.time
        return f"{d[0]:04d}-{d[1]:02d}-{d[2]:02d} {t[0]:02d}:{t[1]:02d}"

    departure = _fmt_dt(first_leg.departure) if first_leg else ""
    arrival = _fmt_dt(last_leg.arrival) if last_leg else None
    duration = sum(leg.duration for leg in item.flights) if item.flights else None
    stops = max(len(item.flights) - 1, 0) if item.flights else None

    return {
        "price": item.price,
        "airlines": list(item.airlines or []),
        "airline": ", ".join(item.airlines) if item.airlines else "unknown",
        "type": item.type,
        "duration_minutes": duration,
        "stops": stops,
        "departure_time": departure or "",
        "arrival_time": arrival,
        "legs": [
            {
                "from": leg.from_airport.code,
                "to": leg.to_airport.code,
                "duration_minutes": leg.duration,
                "plane_type": leg.plane_type,
            }
            for leg in (item.flights or [])
        ],
    }


def search_flights_raw(
    *,
    origin: str,
    destination: str,
    depart_date: str,
    return_date: str | None = None,
    trip_type: Literal["one-way", "round-trip"] = "one-way",
    seat: Literal["economy", "premium-economy", "business", "first"] = "economy",
    adults: int = 1,
    children: int = 0,
    max_stops: int | None = None,
    currency: str = "USD",
    max_results: int = 10,
) -> list[dict[str, Any]]:
    """Call fast-flights and return serialized options."""
    from fast_flights import FlightQuery, Passengers, create_query, get_flights

    flights = [
        FlightQuery(
            date=depart_date,
            from_airport=origin.upper(),
            to_airport=destination.upper(),
            max_stops=max_stops,
        )
    ]
    if trip_type == "round-trip":
        if not return_date:
            raise ValueError("return_date is required for round-trip searches")
        flights.append(
            FlightQuery(
                date=return_date,
                from_airport=destination.upper(),
                to_airport=origin.upper(),
                max_stops=max_stops,
            )
        )

    query = create_query(
        flights=flights,
        seat=seat,
        trip=trip_type,
        passengers=Passengers(adults=adults, children=children),
        currency=currency,
        max_stops=max_stops,
    )
    integration = _build_integration()
    result = get_flights(query, integration=integration)
    serialized = [_serialize_flight(item) for item in list(result)[:max_results]]
    serialized.sort(key=lambda x: x.get("price") or 10**9)
    return serialized


async def upsert_tracked_flight(
    *,
    thread_id: str | None,
    origin: str,
    destination: str,
    depart_date: str,
    return_date: str | None = None,
    trip_type: str = "one-way",
    seat: str = "economy",
    adults: int = 1,
    children: int = 0,
    max_stops: int | None = None,
    currency: str = "USD",
) -> int:
    """Insert or reuse a tracked_flights row; return its id.

    Uses select-then-write because Postgres UNIQUE treats NULLs as distinct,
    so ON CONFLICT is unreliable when return_date / max_stops is NULL.
    """
    factory = get_session_factory()
    depart = date.fromisoformat(depart_date)
    ret = date.fromisoformat(return_date) if return_date else None
    now = datetime.now(timezone.utc)

    async with factory() as session:
        stmt = select(TrackedFlight).where(
            TrackedFlight.origin == origin.upper(),
            TrackedFlight.destination == destination.upper(),
            TrackedFlight.depart_date == depart,
            TrackedFlight.trip_type == trip_type,
            TrackedFlight.seat == seat,
            TrackedFlight.adults == adults,
            TrackedFlight.children == children,
            TrackedFlight.currency == currency,
        )
        if ret is None:
            stmt = stmt.where(TrackedFlight.return_date.is_(None))
        else:
            stmt = stmt.where(TrackedFlight.return_date == ret)
        if max_stops is None:
            stmt = stmt.where(TrackedFlight.max_stops.is_(None))
        else:
            stmt = stmt.where(TrackedFlight.max_stops == max_stops)

        existing = (await session.execute(stmt)).scalar_one_or_none()
        if existing is not None:
            existing.is_active = True
            existing.thread_id = thread_id
            existing.last_scouted_at = now
            await session.commit()
            return int(existing.id)

        row = TrackedFlight(
            thread_id=thread_id,
            origin=origin.upper(),
            destination=destination.upper(),
            depart_date=depart,
            return_date=ret,
            trip_type=trip_type,
            seat=seat,
            adults=adults,
            children=children,
            max_stops=max_stops,
            currency=currency,
            is_active=True,
            last_scouted_at=now,
        )
        session.add(row)
        await session.commit()
        await session.refresh(row)
        return int(row.id)


@tool("scout_flights")
async def scout_flights(
    origin: str,
    destination: str,
    depart_date: str,
    return_date: str | None = None,
    trip_type: Literal["one-way", "round-trip"] = "one-way",
    seat: Literal["economy", "premium-economy", "business", "first"] = "economy",
    adults: int = 1,
    children: int = 0,
    max_stops: int | None = None,
    currency: str = "USD",
    thread_id: str | None = None,
) -> dict[str, Any]:
    """Search Google Flights via fast-flights and register the route for daily price tracking.

    Args:
        origin: IATA airport code, e.g. CDG.
        destination: IATA airport code, e.g. LIS.
        depart_date: Outbound date YYYY-MM-DD.
        return_date: Return date YYYY-MM-DD for round-trips.
        trip_type: one-way or round-trip.
        seat: Cabin class.
        adults: Number of adult passengers.
        children: Number of child passengers.
        max_stops: Optional stop limit (0 = nonstop).
        currency: ISO currency code for prices.
        thread_id: Conversation thread id for attribution (optional).
    """
    try:
        options = search_flights_raw(
            origin=origin,
            destination=destination,
            depart_date=depart_date,
            return_date=return_date,
            trip_type=trip_type,
            seat=seat,
            adults=adults,
            children=children,
            max_stops=max_stops,
            currency=currency,
        )
    except Exception as exc:
        logger.exception("Flight search failed for {} -> {}", origin, destination)
        return {"error": str(exc), "options": [], "tracked_flight_id": None}

    tracked_id: int | None = None
    try:
        tracked_id = await upsert_tracked_flight(
            thread_id=thread_id,
            origin=origin,
            destination=destination,
            depart_date=depart_date,
            return_date=return_date,
            trip_type=trip_type,
            seat=seat,
            adults=adults,
            children=children,
            max_stops=max_stops,
            currency=currency,
        )
    except Exception:
        logger.exception("Failed to upsert tracked flight watchlist row")

    return {
        "tracked_flight_id": tracked_id,
        "currency": currency,
        "options": options,
        "best_price": options[0]["price"] if options else None,
    }


def get_flight_tools() -> list:
    """Return tools for the Flight Scout agent."""
    return [scout_flights]


async def list_active_tracked_flights() -> list[TrackedFlight]:
    """Load all active watchlist rows for the daily cron."""
    factory = get_session_factory()
    async with factory() as session:
        result = await session.execute(
            select(TrackedFlight).where(TrackedFlight.is_active.is_(True))
        )
        return list(result.scalars().all())
