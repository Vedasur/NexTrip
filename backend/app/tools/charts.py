"""AntV chart MCP tools for the Chart Analyst agent."""

from __future__ import annotations

import asyncio
from typing import Any

from loguru import logger

from app.core.config import get_settings

_lock = asyncio.Lock()
_cached_tools: list[Any] | None = None
_client: Any | None = None


async def get_chart_tools() -> list[Any]:
    """Load AntV MCP chart tools over streamable HTTP; cache process-wide.

    Returns an empty list (and logs) when charts are disabled or the MCP
    server is unreachable so flight search still works without charts.
    """
    global _cached_tools, _client

    settings = get_settings()
    if not settings.chart_mcp_enabled:
        return []

    async with _lock:
        if _cached_tools is not None:
            return _cached_tools

        try:
            from langchain_mcp_adapters.client import MultiServerMCPClient

            _client = MultiServerMCPClient(
                {
                    "chart": {
                        "transport": "streamable_http",
                        "url": settings.chart_mcp_url,
                        "timeout": settings.chart_mcp_timeout,
                    }
                }
            )
            tools = await _client.get_tools()
            _cached_tools = list(tools)
            logger.info("Loaded {} AntV chart MCP tools", len(_cached_tools))
        except Exception:
            logger.exception(
                "Failed to load chart MCP tools from {}",
                settings.chart_mcp_url,
            )
            _cached_tools = []
            _client = None

        return _cached_tools


def reset_chart_tools_cache() -> None:
    """Drop the cached tool list (tests / reconnect after outage)."""
    global _cached_tools, _client
    _cached_tools = None
    _client = None
