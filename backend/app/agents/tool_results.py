"""Helpers for reading specialist tool payloads from agent messages."""

from __future__ import annotations

import json
from typing import Any

from langchain_core.messages import ToolMessage
from loguru import logger


def last_tool_result(messages: list[Any], tool_name: str) -> dict[str, Any] | None:
    """Return the parsed payload of the latest ToolMessage for tool_name."""
    for message in reversed(messages):
        if not isinstance(message, ToolMessage) or message.name != tool_name:
            continue
        content = message.content
        if isinstance(content, list):
            content = "".join(
                block.get("text", "") if isinstance(block, dict) else str(block)
                for block in content
            )
        try:
            data = json.loads(content) if isinstance(content, str) else content
        except json.JSONDecodeError:
            logger.warning("{} ToolMessage was not valid JSON", tool_name)
            return None
        return data if isinstance(data, dict) else None
    return None
