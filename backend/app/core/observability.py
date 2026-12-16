"""Langfuse client lifecycle and LangChain CallbackHandler factory."""

from __future__ import annotations

from typing import Any

from loguru import logger

from app.core.config import get_settings

_client: Any | None = None
_enabled: bool = False


def init_langfuse() -> None:
    """Create the Langfuse client from pydantic settings (not raw env)."""
    global _client, _enabled
    settings = get_settings()
    if not settings.langfuse_enabled:
        logger.info("Langfuse disabled (LANGFUSE_ENABLED=false)")
        _client = None
        _enabled = False
        return

    public_key = (
        settings.langfuse_public_key.get_secret_value()
        if settings.langfuse_public_key
        else None
    )
    secret_key = (
        settings.langfuse_secret_key.get_secret_value()
        if settings.langfuse_secret_key
        else None
    )
    if not public_key or not secret_key:
        logger.warning(
            "Langfuse enabled but LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY "
            "missing; tracing and remote prompts disabled"
        )
        _client = None
        _enabled = False
        return

    from langfuse import Langfuse

    _client = Langfuse(
        public_key=public_key,
        secret_key=secret_key,
        base_url=settings.langfuse_host,
        environment=settings.langfuse_environment,
        tracing_enabled=True,
    )
    _enabled = True
    logger.info(
        "Langfuse initialized (host={} environment={})",
        settings.langfuse_host,
        settings.langfuse_environment,
    )


def is_langfuse_enabled() -> bool:
    """Return True when Langfuse was successfully initialized."""
    return _enabled


def get_langfuse_client() -> Any | None:
    """Return the initialized Langfuse client, or None."""
    return _client


def get_langfuse_handler() -> Any | None:
    """Return a LangChain CallbackHandler, or None when Langfuse is off."""
    if not _enabled:
        return None
    from langfuse.langchain import CallbackHandler

    return CallbackHandler()


def shutdown_langfuse() -> None:
    """Flush pending traces so they are not lost on process exit."""
    global _client, _enabled
    if _client is not None:
        try:
            _client.flush()
            logger.info("Langfuse flushed")
        except Exception:
            logger.exception("Langfuse flush failed")
    _client = None
    _enabled = False
