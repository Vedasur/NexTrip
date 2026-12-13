"""Shared FastAPI dependencies and app-state accessors."""

from __future__ import annotations

from typing import Any

from fastapi import Request


def get_compiled_graph(request: Request) -> Any:
    """Return the LangGraph compiled in app lifespan."""
    graph = getattr(request.app.state, "graph", None)
    if graph is None:
        raise RuntimeError("Graph is not initialized")
    return graph
