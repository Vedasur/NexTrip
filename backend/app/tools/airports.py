"""Airport IATA resolution against the bundled OurAirports-derived CSV."""

from __future__ import annotations

import csv
import difflib
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from langchain_core.tools import tool
from loguru import logger

_DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "airports.csv"

_TYPE_RANK = {"large": 0, "medium": 1, "small": 2}

_IATA_RE = re.compile(r"^[A-Za-z]{3}$")


@dataclass(frozen=True, slots=True)
class Airport:
    iata: str
    name: str
    city: str
    country_code: str
    country: str
    type: str  # large | medium | small


def _normalize(text: str) -> str:
    """Casefold and strip accents / punctuation for matching."""
    folded = unicodedata.normalize("NFKD", text or "")
    without_marks = "".join(ch for ch in folded if not unicodedata.combining(ch))
    cleaned = re.sub(r"[^a-z0-9\s]", " ", without_marks.casefold())
    return " ".join(cleaned.split())


def _sort_key(airport: Airport) -> tuple[int, str, str]:
    return (_TYPE_RANK.get(airport.type, 9), airport.city.casefold(), airport.iata)


def _airport_dict(airport: Airport) -> dict[str, str]:
    return {
        "iata": airport.iata,
        "name": airport.name,
        "city": airport.city,
        "country_code": airport.country_code,
        "country": airport.country,
        "type": airport.type,
    }


@lru_cache(maxsize=1)
def load_airports() -> tuple[list[Airport], dict[str, Airport], dict[str, list[Airport]]]:
    """Load airports.csv once: list, by-IATA map, by-normalized-city map."""
    if not _DATA_PATH.is_file():
        logger.error("Airport dataset missing at {}", _DATA_PATH)
        return [], {}, {}

    airports: list[Airport] = []
    by_iata: dict[str, Airport] = {}
    by_city: dict[str, list[Airport]] = {}

    with _DATA_PATH.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            iata = (row.get("iata") or "").strip().upper()
            if not iata:
                continue
            airport = Airport(
                iata=iata,
                name=(row.get("name") or "").strip(),
                city=(row.get("city") or "").strip(),
                country_code=(row.get("country_code") or "").strip().upper(),
                country=(row.get("country") or "").strip(),
                type=(row.get("type") or "small").strip().lower(),
            )
            airports.append(airport)
            by_iata[iata] = airport
            city_key = _normalize(airport.city)
            if city_key:
                by_city.setdefault(city_key, []).append(airport)

    for city_airports in by_city.values():
        city_airports.sort(key=_sort_key)

    logger.debug("Loaded {} airports from {}", len(airports), _DATA_PATH)
    return airports, by_iata, by_city


def is_known_iata(code: str) -> bool:
    """Return True if code is a known 3-letter IATA in the dataset."""
    cleaned = (code or "").strip().upper()
    if not cleaned or not _IATA_RE.match(cleaned):
        return False
    _, by_iata, _ = load_airports()
    return cleaned in by_iata


def _filter_country(
    airports: list[Airport],
    country: str | None,
) -> list[Airport]:
    if not country:
        return airports
    needle = _normalize(country)
    if not needle:
        return airports
    return [
        a
        for a in airports
        if needle in {_normalize(a.country), _normalize(a.country_code)}
        or _normalize(a.country).startswith(needle)
        or needle in _normalize(a.country)
    ]


def find_airports(
    query: str,
    country: str | None = None,
    *,
    limit: int = 20,
) -> list[Airport]:
    """Find airports for a city name, airport name, or IATA code.

    Match order: exact IATA → exact city → substring on city/name → fuzzy.
    Results are ranked large → medium → small.
    """
    raw = (query or "").strip()
    if not raw:
        return []

    airports, by_iata, by_city = load_airports()
    if not airports:
        return []

    # 1) Exact IATA
    if _IATA_RE.match(raw):
        hit = by_iata.get(raw.upper())
        if hit:
            filtered = _filter_country([hit], country)
            return filtered[:limit]

    needle = _normalize(raw)
    if not needle:
        return []

    # 2) Exact city
    exact_city = _filter_country(list(by_city.get(needle, [])), country)
    if exact_city:
        return sorted(exact_city, key=_sort_key)[:limit]

    # 3) Substring on city or airport name (also catch "Heathrow", "Orly")
    # Never treat an empty city as a match — `"" in needle` is True in Python.
    substring: list[Airport] = []
    seen: set[str] = set()
    for airport in airports:
        city_n = _normalize(airport.city)
        name_n = _normalize(airport.name)
        city_hit = bool(city_n) and (
            needle == city_n
            or needle in city_n
            or (len(city_n) >= 3 and city_n in needle)
        )
        name_hit = bool(name_n) and (
            needle in name_n or (len(needle) >= 4 and needle in name_n.split())
        )
        if city_hit or name_hit:
            if airport.iata not in seen:
                seen.add(airport.iata)
                substring.append(airport)
    substring = _filter_country(substring, country)
    if substring:
        return sorted(substring, key=_sort_key)[:limit]

    # 4) Fuzzy city / name (typos: Lisbonne, Barcelone)
    city_keys = list(by_city.keys())
    close_cities = difflib.get_close_matches(needle, city_keys, n=5, cutoff=0.75)
    fuzzy: list[Airport] = []
    for key in close_cities:
        fuzzy.extend(by_city.get(key, []))

    if not fuzzy:
        name_index = {_normalize(a.name): a for a in airports}
        close_names = difflib.get_close_matches(
            needle, list(name_index.keys()), n=5, cutoff=0.7
        )
        fuzzy = [name_index[k] for k in close_names if k in name_index]

    fuzzy = _filter_country(fuzzy, country)
    # Deduplicate while preserving rank order
    deduped: list[Airport] = []
    seen.clear()
    for airport in sorted(fuzzy, key=_sort_key):
        if airport.iata not in seen:
            seen.add(airport.iata)
            deduped.append(airport)
    return deduped[:limit]


def _group_by_city_country(
    airports: list[Airport],
) -> dict[tuple[str, str], list[Airport]]:
    groups: dict[tuple[str, str], list[Airport]] = {}
    for airport in airports:
        key = (airport.city or airport.name, airport.country)
        groups.setdefault(key, []).append(airport)
    for group in groups.values():
        group.sort(key=_sort_key)
    return groups


def _all_airports_code(airports: list[Airport]) -> str:
    # Prefer large+medium for the "search all" shortcut; fall back to all.
    preferred = [a for a in airports if a.type in {"large", "medium"}]
    chosen = preferred or list(airports)
    chosen = sorted(chosen, key=_sort_key)
    return ",".join(a.iata for a in chosen)


def resolve_airport_raw(
    query: str,
    country: str | None = None,
) -> dict[str, Any]:
    """Resolve a traveler place name / code into airport choice statuses."""
    raw = (query or "").strip()
    if not raw:
        return {
            "status": "not_found",
            "query": query,
            "airports": [],
            "suggestions": [],
            "message": "Please provide a city or airport name.",
        }

    matches = find_airports(raw, country)
    if not matches:
        # Soft suggestions without country filter for the note.
        suggestions = find_airports(raw, None, limit=5)
        return {
            "status": "not_found",
            "query": raw,
            "airports": [],
            "suggestions": [_airport_dict(a) for a in suggestions],
            "message": (
                f"No airport found for {raw!r}."
                + (
                    " Did you mean one of the suggestions?"
                    if suggestions
                    else " Try a nearby city or an IATA code."
                )
            ),
        }

    # Exact IATA or single airport → resolved
    if len(matches) == 1 or (_IATA_RE.match(raw) and matches[0].iata == raw.upper()):
        airport = matches[0]
        return {
            "status": "resolved",
            "query": raw,
            "airport": _airport_dict(airport),
            "all_airports_code": airport.iata,
            "message": (
                f"{airport.name} ({airport.iata}) — "
                f"{airport.city}, {airport.country}"
            ),
        }

    groups = _group_by_city_country(matches)
    if len(groups) > 1:
        # Same name in multiple countries / metro areas
        grouped = [
            {
                "city": city,
                "country": country_name,
                "airports": [_airport_dict(a) for a in group],
                "all_airports_code": _all_airports_code(group),
            }
            for (city, country_name), group in sorted(
                groups.items(), key=lambda item: (-len(item[1]), item[0][1], item[0][0])
            )
        ]
        return {
            "status": "ambiguous_city",
            "query": raw,
            "groups": grouped,
            "airports": [_airport_dict(a) for a in matches],
            "message": (
                f"{raw!r} matches airports in multiple places. "
                "Ask the traveler which city/country (or airport) to use."
            ),
        }

    # Single city with multiple airports
    airports = sorted(matches, key=_sort_key)
    return {
        "status": "multiple_airports",
        "query": raw,
        "city": airports[0].city,
        "country": airports[0].country,
        "airports": [_airport_dict(a) for a in airports],
        "all_airports_code": _all_airports_code(airports),
        "message": (
            f"{airports[0].city}, {airports[0].country} has "
            f"{len(airports)} airports. Ask the traveler to pick one "
            "or search all of them."
        ),
    }


@tool("resolve_airport")
def resolve_airport(
    query: str,
    country: str | None = None,
) -> dict[str, Any]:
    """Resolve a city, airport name, or IATA code to airport options.

    Use this before search_flights when the traveler gave a place name
    instead of an IATA code. Never guess codes — call this tool.

    Statuses:
    - resolved: one clear airport (use airport.iata)
    - multiple_airports: one city, several airports (list them; offer
      all_airports_code to search all large/medium together)
    - ambiguous_city: same name in multiple countries/cities (ask which)
    - not_found: no match (share suggestions if any)

    Args:
        query: City, airport name, or 3-letter IATA code (e.g. Paris, Heathrow, CDG).
        country: Optional country name or ISO code to disambiguate (e.g. France, FR).
    """
    try:
        result = resolve_airport_raw(query, country)
    except Exception as exc:
        logger.exception("resolve_airport failed for query={!r}", query)
        return {
            "status": "not_found",
            "query": query,
            "airports": [],
            "suggestions": [],
            "message": f"Airport lookup failed: {exc}",
        }
    logger.info(
        "resolve_airport query={!r} country={!r} status={}",
        query,
        country,
        result.get("status"),
    )
    return result
