"""Deal Finder tools — SerpApi Google Flights Deals (always priced in EUR)."""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Literal
from urllib.parse import quote_plus

from langchain_core.tools import tool
from loguru import logger

from app.core.config import get_settings
from app.tools.airports import is_known_iata, resolve_airport
from app.tools.serpapi import serpapi_get

TripType = Literal["one-way", "round-trip"]
TravelClass = Literal["economy", "premium-economy", "business", "first"]
StopsFilter = Literal["any", "nonstop", "1-or-fewer", "2-or-fewer"]

DEALS_CURRENCY = "EUR"
_MAX_DEALS = 20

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

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _normalize_airport_codes(value: str) -> tuple[str, list[str]]:
    """Uppercase/strip a single code or comma-separated codes; return joined + list."""
    codes = [part.strip().upper() for part in value.split(",") if part.strip()]
    return ",".join(codes), codes


def _invalid_airport_codes(codes: list[str]) -> list[str]:
    return [code for code in codes if not is_known_iata(code)]


def _parse_date_param(value: str | None, field: str) -> list[str] | None:
    """Return one or two ISO dates, or raise ValueError when the value is invalid."""
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    parts = [part.strip() for part in cleaned.split(",") if part.strip()]
    if len(parts) not in {1, 2}:
        raise ValueError(
            f"{field} must be one YYYY-MM-DD date or two comma-separated dates."
        )
    parsed: list[date] = []
    for part in parts:
        if not _DATE_RE.match(part):
            raise ValueError(f"{field} must use YYYY-MM-DD.")
        try:
            parsed.append(date.fromisoformat(part))
        except ValueError as exc:
            raise ValueError(f"{field} is not a real calendar date.") from exc
    if len(parsed) == 2 and parsed[0] > parsed[1]:
        raise ValueError(f"{field} range start must be on or before the end.")
    return parts


def _date_validation_error(
    *,
    outbound_date: str | None,
    return_date: str | None,
    trip_type: TripType | None,
) -> str | None:
    """Return a traveler-facing error when date filters cannot be sent to SerpApi."""
    try:
        outbound_parts = _parse_date_param(outbound_date, "outbound_date")
        return_parts = _parse_date_param(return_date, "return_date")
    except ValueError as exc:
        return str(exc)

    effective_trip = trip_type or ("round-trip" if return_date else None)
    if effective_trip == "one-way" and return_parts:
        return "One-way deals cannot include a return date."
    if return_parts and not outbound_parts:
        return "A return date needs an outbound date as well."
    if outbound_parts and return_parts and len(outbound_parts) != len(return_parts):
        return (
            "A single return date must be paired with a single outbound date; "
            "a return window must be paired with an outbound window."
        )
    # SerpApi: a single outbound date on a round trip requires a single return date.
    if (
        outbound_parts
        and len(outbound_parts) == 1
        and trip_type != "one-way"
        and not return_parts
    ):
        return (
            "Round-trip deals with one exact departure date also need a return date. "
            "Say if the trip is one-way."
        )
    return None


def _google_flights_link(
    *,
    origin: str | None,
    destination: str | None,
    outbound_date: str | None,
    return_date: str | None,
    one_way: bool,
) -> str | None:
    """Short Google Flights search URL built from airports and dates."""
    if not origin or not destination:
        return None
    query = f"Flights from {origin} to {destination}"
    if outbound_date:
        query += f" on {outbound_date}"
    if return_date and not one_way:
        query += f" returning {return_date}"
    elif one_way:
        query += " one way"
    return (
        "https://www.google.com/travel/flights"
        f"?q={quote_plus(query)}&curr={DEALS_CURRENCY}"
    )


def _serialize_deal(item: dict[str, Any], *, one_way: bool) -> dict[str, Any] | None:
    price = item.get("price")
    if price is None:
        return None
    origin = item.get("departure_airport_code")
    destination = item.get("arrival_airport_code")
    outbound = item.get("outbound_date")
    inbound = item.get("return_date")
    discount = item.get("discount_percentage")
    return {
        "destination": item.get("name") or "",
        "country": item.get("country") or "",
        "price": float(price),
        "currency": DEALS_CURRENCY,
        "average_price": (
            float(item["average_price"])
            if item.get("average_price") is not None
            else None
        ),
        "discount_percentage": float(discount) if discount is not None else None,
        "outbound_date": outbound,
        "return_date": inbound,
        "departure_airport": origin,
        "arrival_airport": destination,
        "airline": item.get("airline"),
        "stops": item.get("stops"),
        "duration_minutes": item.get("flight_duration"),
        "description": item.get("description"),
        "highlights": item.get("highlights"),
        "flight_link": _google_flights_link(
            origin=origin,
            destination=destination,
            outbound_date=outbound,
            return_date=inbound,
            one_way=one_way or not inbound,
        ),
    }


def _rank_deals(deals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Highest discount first, then lowest price; missing discounts last."""

    def _key(deal: dict[str, Any]) -> tuple[int, float, float]:
        discount = deal.get("discount_percentage")
        price = float(deal.get("price") or 10**9)
        if discount is None:
            return (1, 0.0, price)
        return (0, -float(discount), price)

    return sorted(deals, key=_key)


def _result_limit(max_results: int | None) -> int:
    settings = get_settings()
    if max_results is None:
        return max(settings.flight_deals_default_results, 0)
    return min(max(int(max_results), 0), _MAX_DEALS)


def search_flight_deals_raw(
    *,
    departure: str,
    outbound_date: str | None = None,
    return_date: str | None = None,
    trip_type: TripType | None = None,
    travel_class: TravelClass | None = None,
    adults: int = 1,
    children: int = 0,
    stops: StopsFilter | None = None,
    max_price: float | None = None,
    max_results: int | None = None,
) -> dict[str, Any]:
    """Call SerpApi google_flights_deals and return ranked EUR deals."""
    settings = get_settings()
    departure_codes, _ = _normalize_airport_codes(departure)
    limit = _result_limit(max_results)
    one_way = trip_type == "one-way"

    params: dict[str, Any] = {
        "engine": "google_flights_deals",
        "departure_id": departure_codes,
        "currency": DEALS_CURRENCY,
        "hl": settings.flight_locale_hl,
        "gl": settings.flight_locale_gl,
        "adults": adults,
        "children": children,
    }
    if trip_type:
        params["type"] = _TRIP_TYPE_TO_SERPAPI[trip_type]
    if travel_class:
        params["travel_class"] = _TRAVEL_CLASS_TO_SERPAPI[travel_class]
    if outbound_date:
        params["outbound_date"] = outbound_date.strip()
    if return_date and not one_way:
        params["return_date"] = return_date.strip()
    if stops:
        params["stops"] = _STOPS_TO_SERPAPI[stops]
    if max_price is not None:
        params["max_price"] = int(max_price)

    data = serpapi_get(params, timeout=90.0)
    if data.get("error"):
        raise RuntimeError(str(data["error"]))

    serialized = [
        deal
        for item in (data.get("deals") or [])
        if (deal := _serialize_deal(item, one_way=one_way)) is not None
    ]
    ranked = _rank_deals(serialized)[:limit]
    status = "ok" if ranked else "no_results"
    return {
        "status": status,
        "departure": departure_codes,
        "currency": DEALS_CURRENCY,
        "outbound_date": outbound_date,
        "return_date": return_date,
        "trip_type": trip_type,
        "travel_class": travel_class,
        "requested_count": limit,
        "found_count": len(ranked),
        "deals": ranked,
        "best_price": ranked[0]["price"] if ranked else None,
        "note": (
            None
            if ranked
            else "No flight deals were found for this departure and these filters."
        ),
    }


@tool("search_flight_deals")
def search_flight_deals(
    departure: str | None = None,
    outbound_date: str | None = None,
    return_date: str | None = None,
    trip_type: TripType | None = None,
    travel_class: TravelClass | None = None,
    adults: int = 1,
    children: int = 0,
    stops: StopsFilter | None = None,
    max_price: float | None = None,
    max_results: int | None = None,
) -> dict[str, Any]:
    """Search Google Flights Deals via SerpApi. Prices are always in EUR.

    Required: departure as IATA code(s), e.g. CDG or CDG,ORY.
    Resolve city names with resolve_airport first. Dates, trip type, cabin,
    stops, passengers, and max price are optional.

    If departure is missing, returns status=missing_parameters.
    Unknown codes return status=invalid_airport without calling SerpApi.
    A round trip with one exact departure date also needs a return date.

    Args:
        departure: IATA code(s) for the departure airport(s).
        outbound_date: YYYY-MM-DD, or two comma-separated dates for a window.
        return_date: YYYY-MM-DD, or a matching two-date window. Not for one-way.
        trip_type: one-way or round-trip. Omit to use the API default.
        travel_class: Cabin class. Omit to use the API default.
        adults: Number of adult passengers (default 1).
        children: Number of child passengers (default 0).
        stops: any | nonstop | 1-or-fewer | 2-or-fewer.
        max_price: Optional maximum ticket price in EUR.
        max_results: How many deals to return (default 5).
    """
    if not departure or not departure.strip():
        return {
            "status": "missing_parameters",
            "missing": ["departure"],
            "question": "Please provide the departure city or airport so I can search deals.",
            "currency": DEALS_CURRENCY,
            "deals": [],
            "best_price": None,
        }

    departure_joined, departure_codes = _normalize_airport_codes(departure)
    invalid = _invalid_airport_codes(departure_codes)
    if invalid:
        return {
            "status": "invalid_airport",
            "invalid_codes": invalid,
            "question": (
                "These airport codes are not recognized: "
                + ", ".join(invalid)
                + ". Use resolve_airport with a city or airport name first."
            ),
            "currency": DEALS_CURRENCY,
            "deals": [],
            "best_price": None,
        }

    date_error = _date_validation_error(
        outbound_date=outbound_date,
        return_date=return_date,
        trip_type=trip_type,
    )
    if date_error:
        missing: list[str] = []
        if "return date" in date_error.lower():
            missing.append("return_date")
        elif "outbound" in date_error.lower():
            missing.append("outbound_date")
        return {
            "status": "missing_parameters" if missing else "invalid_parameters",
            "missing": missing,
            "question": date_error,
            "currency": DEALS_CURRENCY,
            "deals": [],
            "best_price": None,
        }

    try:
        result = search_flight_deals_raw(
            departure=departure_joined,
            outbound_date=outbound_date,
            return_date=return_date,
            trip_type=trip_type,
            travel_class=travel_class,
            adults=adults,
            children=children,
            stops=stops,
            max_price=max_price,
            max_results=max_results,
        )
    except Exception as exc:
        logger.exception("Flight deals search failed for departure={}", departure_joined)
        return {
            "status": "error",
            "error": str(exc),
            "currency": DEALS_CURRENCY,
            "deals": [],
            "best_price": None,
        }

    return result


def get_deal_tools() -> list:
    """Return tools for the Deal Finder agent."""
    return [resolve_airport, search_flight_deals]
