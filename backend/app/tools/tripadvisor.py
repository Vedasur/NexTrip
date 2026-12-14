"""Vacation Planner tools — SerpApi TripAdvisor search + place details."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any, Literal

import httpx
from langchain_core.tools import tool
from loguru import logger

from app.core.config import get_settings

SERPAPI_ENDPOINT = "https://serpapi.com/search.json"

_PLACE_TYPES = {"hotels": "ACCOMMODATION", "restaurants": "EATERY"}
_DETAILS_TIMEOUT_SECONDS = 25.0


def _serpapi_get(params: dict[str, Any], timeout: float = 60.0) -> dict[str, Any]:
    settings = get_settings()
    payload = {
        **params,
        "api_key": settings.serpapi_api_key.get_secret_value(),
    }
    with httpx.Client(timeout=timeout) as client:
        response = client.get(SERPAPI_ENDPOINT, params=payload)
        if response.is_error:
            # httpx error messages embed the request URL, which carries api_key.
            raise RuntimeError(
                f"SerpApi {params.get('engine')} returned HTTP {response.status_code}"
            )
        return response.json()


def _search_places(
    query: str,
    category: Literal["hotels", "restaurants"],
    limit: int = 10,
) -> list[dict[str, Any]]:
    ssrc = "h" if category == "hotels" else "r"
    data = _serpapi_get(
        {
            "engine": "tripadvisor",
            "q": query,
            "ssrc": ssrc,
            "limit": limit,
        }
    )
    if data.get("error"):
        logger.warning(
            "SerpApi TripAdvisor search failed query={!r}: {}", query, data["error"]
        )
        return []

    places = data.get("places") or []
    expected_type = _PLACE_TYPES[category]
    results: list[dict[str, Any]] = []
    for item in places:
        place_id = item.get("place_id")
        if place_id is None:
            continue
        place_type = item.get("place_type")
        if place_type is not None and place_type != expected_type:
            continue
        results.append(
            {
                "place_id": place_id,
                "name": item.get("title"),
                "rating": item.get("rating"),
                "reviews": item.get("reviews"),
                "location": item.get("location"),
                "description": item.get("description"),
                "category": category,
            }
        )
    return results


def _place_details(place_id: int | str) -> dict[str, Any]:
    data = _serpapi_get(
        {
            "engine": "tripadvisor_place",
            "place_id": place_id,
        },
        timeout=_DETAILS_TIMEOUT_SECONDS,
    )
    return data.get("place_result") or data


def _safe_place_details(place_id: int | str) -> dict[str, Any]:
    """Fetch place details; on failure return {} so the search hit is still usable."""
    try:
        return _place_details(place_id)
    except httpx.TimeoutException:
        logger.warning("TripAdvisor place details timed out place_id={}", place_id)
    except RuntimeError as exc:
        logger.warning("TripAdvisor place details failed place_id={}: {}", place_id, exc)
    except Exception:
        logger.exception("Failed to fetch TripAdvisor place_id={}", place_id)
    return {}


def _cheapest_offer_price(place: dict[str, Any]) -> float | None:
    prices = place.get("prices") or {}
    offers = prices.get("offers") or []
    extracted = [
        float(o["extracted_price"])
        for o in offers
        if o.get("extracted_price") is not None
    ]
    if extracted:
        return min(extracted)
    price_range = place.get("price_range") or {}
    low = price_range.get("low")
    return float(low) if low is not None else None


def _rank_and_filter(
    candidates: list[dict[str, Any]],
    budget_per_night: float | None,
    top_n: int,
) -> list[dict[str, Any]]:
    if not candidates:
        return []

    with ThreadPoolExecutor(max_workers=len(candidates)) as pool:
        all_details = list(
            pool.map(_safe_place_details, [c["place_id"] for c in candidates])
        )

    enriched: list[dict[str, Any]] = []
    for candidate, details in zip(candidates, all_details):
        price = _cheapest_offer_price(details)
        if budget_per_night is not None and price is not None and price > budget_per_night:
            continue

        rating = candidate.get("rating") or details.get("rating") or 0.0
        enriched.append(
            {
                **candidate,
                "rating": rating,
                "price": price,
                "price_range": details.get("price_range"),
                "hotel_stars": details.get("hotel_stars"),
                "subratings": details.get("subratings"),
                "amenities": [
                    a.get("name") for a in (details.get("amenities") or [])[:12]
                ],
                "offers": (details.get("prices") or {}).get("offers", [])[:3],
            }
        )

    enriched.sort(key=lambda x: (x.get("rating") or 0.0), reverse=True)
    return enriched[:top_n]


@tool("search_hotels")
def search_hotels(
    query: str,
    budget_per_night: float | None = None,
    limit: int = 8,
    top_n: int = 5,
) -> list[dict[str, Any]]:
    """Search TripAdvisor hotels by query, filter by nightly budget, rank by rating.

    Args:
        query: Destination or hotel search string, e.g. "Rome boutique hotels".
        budget_per_night: Max nightly price in the search currency; None skips filter.
        limit: How many search hits to enrich with place details.
        top_n: How many ranked hotels to return.
    """
    candidates = _search_places(query, category="hotels", limit=limit)
    return _rank_and_filter(candidates, budget_per_night, top_n)


@tool("search_restaurants")
def search_restaurants(
    query: str,
    budget_per_person: float | None = None,
    limit: int = 8,
    top_n: int = 5,
) -> list[dict[str, Any]]:
    """Search TripAdvisor restaurants by query, optionally filter by budget, rank by rating.

    Args:
        query: Destination or restaurant search string, e.g. "Lisbon seafood".
        budget_per_person: Soft max for price_range.low when available.
        limit: How many search hits to enrich with place details.
        top_n: How many ranked restaurants to return.
    """
    candidates = _search_places(query, category="restaurants", limit=limit)
    return _rank_and_filter(candidates, budget_per_person, top_n)


def get_planner_tools() -> list:
    """Return tools for the Vacation Planner agent."""
    return [search_hotels, search_restaurants]
