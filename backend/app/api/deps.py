"""Shared FastAPI dependencies and app-state accessors."""

from __future__ import annotations

from typing import Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import get_settings

_bearer = HTTPBearer(auto_error=False)


def get_compiled_graph(request: Request) -> Any:
    """Return the LangGraph compiled in app lifespan."""
    graph = getattr(request.app.state, "graph", None)
    if graph is None:
        raise RuntimeError("Graph is not initialized")
    return graph


async def require_backend_api_key(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> None:
    """Require Authorization: Bearer <BACKEND_API_KEY> on /v1 endpoints."""
    expected = get_settings().backend_api_key.get_secret_value()
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if credentials.credentials != expected:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key",
            headers={"WWW-Authenticate": "Bearer"},
        )
