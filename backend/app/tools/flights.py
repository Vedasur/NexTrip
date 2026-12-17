"""Flight Scout tools — SerpApi Google Flights search + price insights."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from langchain_core.tools import tool
from loguru import logger

from app.core.config import get_settings
from app.tools.airports import is_known_iata, resolve_airport
from app.tools.serpapi import serpapi_get

TripType = Literal["one-way", "round-trip"]
TravelClass = Literal["economy", "premium-economy", "business", "first"]
StopsFilter = Literal["any", "nonstop", "1-or-fewer", "2-or-fewer"]

_TRIP_TYPE_TO_SERPAPI = {"round-trip": 1, "one-way": 2}
_TRAVEL_CLASS_TO_SERPAPI = {
    "economy": 1,
    "premium-economy": 2,
    "business": 3,
    "first": 4,
}
_STOPS_TO_SERPAPI = {
    "any": 0,
    "nonstop": 1,
    "1-or-fewer": 2,
    "2-or-fewer": 3,
}

_REQUIRED_LABELS = {
    "origin": "origin city or airport",
    "destination": "destination city or airport",
    "outbound_date": "outbound date (YYYY-MM-DD)",
    "trip_type": "trip type (one-way or round-trip)",
    "travel_class": "travel class (economy, premium-economy, business, or first)",
    "return_date": "return date (YYYY-MM-DD) for round-trip",
}


def _normalize_airport_codes(value: str) -> tuple[str, list[str]]:
    """Uppercase/strip a single code or comma-separated codes; return joined + list."""
    codes = [part.strip().upper() for part in value.split(",") if part.strip()]
    return ",".join(codes), codes


def _invalid_airport_codes(codes: list[str]) -> list[str]:
    return [code for code in codes if not is_known_iata(code)]


def _missing_parameters(
    *,
    origin: str | None,
    destination: str | None,
    outbound_date: str | None,
    trip_type: TripType | None,
    travel_class: TravelClass | None,
    return_date: str | None,
) -> list[str]:
    missing: list[str] = []
    if not origin:
        missing.append("origin")
    if not destination:
        missing.append("destination")
    if not outbound_date:
        missing.append("outbound_date")
    if not trip_type:
        missing.append("trip_type")
    if not travel_class:
        missing.append("travel_class")
    if trip_type == "round-trip" and not return_date:
        missing.append("return_date")
    return missing


def _question_for_missing(missing: list[str]) -> str:
    labels = [_REQUIRED_LABELS.get(key, key) for key in missing]
    if len(labels) == 1:
        return f"Please provide the {labels[0]} so I can search flights."
    joined = ", ".join(labels[:-1]) + f", and {labels[-1]}"
    return f"Please provide the {joined} so I can search flights."


def _serialize_leg(leg: dict[str, Any]) -> dict[str, Any]:
    dep = leg.get("departure_airport") or {}
    arr = leg.get("arrival_airport") or {}
    return {
        "airline": leg.get("airline"),
        "flight_number": leg.get("flight_number"),
        "airplane": leg.get("airplane"),
        "travel_class": leg.get("travel_class"),
        "duration_minutes": leg.get("duration"),
        "from": dep.get("id"),
        "from_name": dep.get("name"),
        "departure_time": dep.get("time"),
        "to": arr.get("id"),
        "to_name": arr.get("name"),
        "arrival_time": arr.get("time"),
    }


def _serialize_flight(item: dict[str, Any], currency: str) -> dict[str, Any]:
    legs = [_serialize_leg(leg) for leg in (item.get("flights") or [])]
    layovers = item.get("layovers") or []
    first = legs[0] if legs else {}
    last = legs[-1] if legs else {}
    airlines = sorted(
        {leg.get("airline") for leg in legs if leg.get("airline")}
    )
    flight_numbers = [
        leg.get("flight_number") for leg in legs if leg.get("flight_number")
    ]
    return {
        "price": item.get("price"),
        "currency": currency,
        "type": item.get("type"),
        "airline": ", ".join(airlines) if airlines else "unknown",
        "airlines": airlines,
        "airline_logo": item.get("airline_logo"),
        "total_duration_minutes": item.get("total_duration"),
        "stops": max(len(legs) - 1, 0) if legs else len(layovers),
        "departure_time": first.get("departure_time"),
        "arrival_time": last.get("arrival_time"),
        "flight_numbers": flight_numbers,
        "layovers": [
            {
                "id": stop.get("id"),
                "name": stop.get("name"),
                "duration_minutes": stop.get("duration"),
            }
            for stop in layovers
        ],
        "legs": legs,
        "carbon_emissions": item.get("carbon_emissions"),
        "departure_token": item.get("departure_token"),
    }


def _serialize_price_insights(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    if not raw:
        return None
    history: list[dict[str, Any]] = []
    for pair in raw.get("price_history") or []:
        if not isinstance(pair, (list, tuple)) or len(pair) < 2:
            continue
        ts, price = pair[0], pair[1]
        try:
            day = datetime.fromtimestamp(int(ts), tz=timezone.utc).date().isoformat()
        except (TypeError, ValueError, OSError, OverflowError):
            continue
        history.append({"date": day, "price": price})
    return {
        "lowest_price": raw.get("lowest_price"),
        "price_level": raw.get("price_level"),
        "typical_price_range": raw.get("typical_price_range"),
        "price_history": history,
    }


def search_flights_raw(
    *,
    origin: str,
    destination: str,
    outbound_date: str,
    return_date: str | None = None,
    trip_type: TripType = "one-way",
    travel_class: TravelClass = "economy",
    adults: int = 1,
    children: int = 0,
    stops: StopsFilter = "any",
    currency: str | None = None,
    max_price: float | None = None,
    max_results: int | None = None,
) -> dict[str, Any]:
    """Call SerpApi google_flights and return serialized options + price insights."""
    settings = get_settings()
    currency = (currency or settings.flight_default_currency).upper()
    limit = max_results if max_results is not None else settings.flight_default_results
    origin_codes, _ = _normalize_airport_codes(origin)
    destination_codes, _ = _normalize_airport_codes(destination)

    params: dict[str, Any] = {
        "engine": "google_flights",
        "departure_id": origin_codes,
        "arrival_id": destination_codes,
        "outbound_date": outbound_date,
        "type": _TRIP_TYPE_TO_SERPAPI[trip_type],
        "travel_class": _TRAVEL_CLASS_TO_SERPAPI[travel_class],
        "adults": adults,
        "children": children,
        "stops": _STOPS_TO_SERPAPI[stops],
        "currency": currency,
        "hl": settings.flight_locale_hl,
        "gl": settings.flight_locale_gl,
        "sort_by": 2,  # price
        "deep_search": str(settings.flight_deep_search).lower(),
    }
    if trip_type == "round-trip":
        if not return_date:
            raise ValueError("return_date is required for round-trip searches")
        params["return_date"] = return_date
    if max_price is not None:
        params["max_price"] = int(max_price)

    data = serpapi_get(params, timeout=90.0)
    if data.get("error"):
        raise RuntimeError(str(data["error"]))

    combined = list(data.get("best_flights") or []) + list(
        data.get("other_flights") or []
    )
    options = [_serialize_flight(item, currency) for item in combined]
    options = [o for o in options if o.get("price") is not None]
    options.sort(key=lambda x: x.get("price") or 10**9)
    options = options[: max(limit, 0)]

    return {
        "status": "ok",
        "currency": currency,
        "options": options,
        "best_price": options[0]["price"] if options else None,
        "price_insights": _serialize_price_insights(data.get("price_insights")),
        "note": (
            "Round-trip prices are for the full trip; listed itineraries are "
            "outbound legs. Return-leg details need a follow-up departure_token "
            "request (not performed here)."
            if trip_type == "round-trip"
            else None
        ),
    }


@tool("search_flights")
def search_flights(
    origin: str | None = None,
    destination: str | None = None,
    outbound_date: str | None = None,
    return_date: str | None = None,
    trip_type: TripType | None = None,
    travel_class: TravelClass | None = None,
    adults: int = 1,
    children: int = 0,
    stops: StopsFilter = "any",
    currency: str | None = None,
    max_price: float | None = None,
    max_results: int | None = None,
) -> dict[str, Any]:
    """Search Google Flights via SerpApi and return top options plus price insights.

    Required: origin, destination, outbound_date, trip_type, travel_class.
    Also required when trip_type is round-trip: return_date.
    If any required field is missing, returns status=missing_parameters instead
    of calling SerpApi — ask the traveler for those fields.

    Resolve city names with resolve_airport first; pass IATA codes here.
    origin/destination may be a single code (CDG) or comma-separated codes
    (CDG,ORY) to search several airports at once.

    Args:
        origin: IATA code(s), e.g. CDG or CDG,ORY.
        destination: IATA code(s), e.g. LIS or JFK,LGA,EWR.
        outbound_date: Outbound date YYYY-MM-DD.
        return_date: Return date YYYY-MM-DD for round-trips.
        trip_type: one-way or round-trip.
        travel_class: Cabin class.
        adults: Number of adult passengers (default 1).
        children: Number of child passengers (default 0).
        stops: any | nonstop | 1-or-fewer | 2-or-fewer.
        currency: ISO currency code for prices.
        max_price: Optional maximum ticket price filter.
        max_results: How many options to return (default 10).
    """
    missing = _missing_parameters(
        origin=origin,
        destination=destination,
        outbound_date=outbound_date,
        trip_type=trip_type,
        travel_class=travel_class,
        return_date=return_date,
    )
    if missing:
        question = _question_for_missing(missing)
        return {
            "status": "missing_parameters",
            "missing": missing,
            "question": question,
            "options": [],
            "price_insights": None,
            "best_price": None,
        }

    assert origin and destination and outbound_date and trip_type and travel_class
    origin_joined, origin_codes = _normalize_airport_codes(origin)
    destination_joined, destination_codes = _normalize_airport_codes(destination)
    invalid = _invalid_airport_codes(origin_codes + destination_codes)
    if invalid:
        return {
            "status": "invalid_airport",
            "invalid_codes": invalid,
            "question": (
                "These airport codes are not recognized: "
                + ", ".join(invalid)
                + ". Use resolve_airport with a city or airport name first."
            ),
            "options": [],
            "price_insights": None,
            "best_price": None,
        }

    try:
        result = search_flights_raw(
            origin=origin_joined,
            destination=destination_joined,
            outbound_date=outbound_date,
            return_date=return_date,
            trip_type=trip_type,
            travel_class=travel_class,
            adults=adults,
            children=children,
            stops=stops,
            currency=currency,
            max_price=max_price,
            max_results=max_results,
        )
    except Exception as exc:
        logger.exception(
            "Flight search failed for {} -> {}",
            origin_joined,
            destination_joined,
        )
        return {
            "status": "error",
            "error": str(exc),
            "options": [],
            "price_insights": None,
            "best_price": None,
        }

    return {
        **result,
        "origin": origin_joined,
        "destination": destination_joined,
        "outbound_date": outbound_date,
        "return_date": return_date,
        "trip_type": trip_type,
        "travel_class": travel_class,
    }


def get_flight_tools() -> list:
    """Return tools for the Flight Scout agent."""
    return [resolve_airport, search_flights]
