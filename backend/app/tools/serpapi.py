"""Shared SerpApi HTTP client helper."""

from __future__ import annotations

from typing import Any

import httpx

from app.core.config import get_settings

SERPAPI_ENDPOINT = "https://serpapi.com/search.json"


def serpapi_get(params: dict[str, Any], timeout: float = 60.0) -> dict[str, Any]:
    """GET SerpApi search.json; raise RuntimeError without leaking the api_key."""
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
