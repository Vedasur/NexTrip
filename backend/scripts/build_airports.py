"""Download OurAirports data and write a compact IATA airport CSV.

Public-domain sources:
  https://davidmegginson.github.io/ourairports-data/airports.csv
  https://davidmegginson.github.io/ourairports-data/countries.csv

Usage (from repo root):
  uv run --package nextrip-backend python backend/scripts/build_airports.py
"""

from __future__ import annotations

import csv
import io
import sys
import urllib.request
from pathlib import Path

AIRPORTS_URL = (
    "https://davidmegginson.github.io/ourairports-data/airports.csv"
)
COUNTRIES_URL = (
    "https://davidmegginson.github.io/ourairports-data/countries.csv"
)

ALLOWED_TYPES = {"large_airport", "medium_airport", "small_airport"}

OUTPUT_COLUMNS = ("iata", "name", "city", "country_code", "country", "type")

# Resolve relative to this script so it works from any cwd.
_SCRIPT_DIR = Path(__file__).resolve().parent
_OUTPUT_PATH = _SCRIPT_DIR.parent / "app" / "data" / "airports.csv"


def _download_csv(url: str) -> list[dict[str, str]]:
    with urllib.request.urlopen(url, timeout=120) as response:
        text = response.read().decode("utf-8")
    reader = csv.DictReader(io.StringIO(text))
    return list(reader)


def _country_names(rows: list[dict[str, str]]) -> dict[str, str]:
    return {
        (row.get("code") or "").strip(): (row.get("name") or "").strip()
        for row in rows
        if (row.get("code") or "").strip()
    }


def _normalize_type(raw: str) -> str:
    # large_airport -> large, etc.
    return raw.removesuffix("_airport") if raw.endswith("_airport") else raw


def _clean_city(raw: str) -> str:
    """Strip parentheticals: 'Paris (Roissy-en-France, …)' -> 'Paris'."""
    text = (raw or "").strip()
    if "(" in text:
        text = text.split("(", 1)[0].strip()
    return text


def build(output_path: Path = _OUTPUT_PATH) -> int:
    print(f"Downloading airports from {AIRPORTS_URL} …")
    airports = _download_csv(AIRPORTS_URL)
    print(f"Downloading countries from {COUNTRIES_URL} …")
    countries = _country_names(_download_csv(COUNTRIES_URL))

    kept: list[dict[str, str]] = []
    seen_iata: set[str] = set()
    for row in airports:
        iata = (row.get("iata_code") or "").strip().upper()
        if not iata or len(iata) != 3:
            continue
        if (row.get("scheduled_service") or "").strip().lower() != "yes":
            continue
        airport_type = (row.get("type") or "").strip()
        if airport_type not in ALLOWED_TYPES:
            continue
        if iata in seen_iata:
            # Prefer the first (OurAirports order); skip duplicates.
            continue
        seen_iata.add(iata)
        country_code = (row.get("iso_country") or "").strip().upper()
        kept.append(
            {
                "iata": iata,
                "name": (row.get("name") or "").strip(),
                "city": _clean_city(row.get("municipality") or ""),
                "country_code": country_code,
                "country": countries.get(country_code, country_code),
                "type": _normalize_type(airport_type),
            }
        )

    # Rank large first so consumers that iterate in file order benefit.
    type_rank = {"large": 0, "medium": 1, "small": 2}
    kept.sort(
        key=lambda r: (
            type_rank.get(r["type"], 9),
            r["city"].casefold(),
            r["iata"],
        )
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=OUTPUT_COLUMNS)
        writer.writeheader()
        writer.writerows(kept)

    print(f"Wrote {len(kept)} airports to {output_path}")
    return len(kept)


if __name__ == "__main__":
    try:
        count = build()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
    if count == 0:
        print("ERROR: no airports written", file=sys.stderr)
        sys.exit(1)
