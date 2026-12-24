"""Advisor web research tool powered by Tavily."""

from __future__ import annotations

from langchain_tavily import TavilySearch

from app.core.config import get_settings


def build_web_research_tool() -> TavilySearch:
    """Return a Tavily search tool configured for destination research."""
    settings = get_settings()
    return TavilySearch(
        name="destination_web_research",
        description=(
            "Search the web for up-to-date travel destination information: "
            "best time to visit, low season, typical daily budget, visa and "
            "accessibility (car rental vs public transport), cities to visit "
            "with pros, recommended stay duration, and destination downsides. "
            "Pass a focused natural-language query."
        ),
        max_results=5,
        search_depth="advanced",
        include_answer=True,
        topic="general",
        tavily_api_key=settings.tavily_api_key.get_secret_value(),
    )
