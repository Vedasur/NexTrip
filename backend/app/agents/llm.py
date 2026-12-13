"""Shared ChatOpenAI factory."""

from __future__ import annotations

from langchain_openai import ChatOpenAI

from app.core.config import get_settings


def get_chat_model() -> ChatOpenAI:
    """Build the configured OpenAI chat model."""
    settings = get_settings()
    kwargs: dict = {
        "model": settings.openai_model,
        "api_key": settings.openai_api_key.get_secret_value(),
    }
    # Some models (e.g. reasoning models) reject any non-default temperature.
    if settings.openai_temperature is not None:
        kwargs["temperature"] = settings.openai_temperature
    if settings.openai_base_url:
        kwargs["base_url"] = settings.openai_base_url
    return ChatOpenAI(**kwargs)
