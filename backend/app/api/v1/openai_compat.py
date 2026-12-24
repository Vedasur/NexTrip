"""OpenAI-compatible /v1 endpoints for Open WebUI."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from langchain_core.messages import AIMessage, HumanMessage
from loguru import logger

from app.agents.llm import get_chat_model
from app.api.deps import get_compiled_graph, require_backend_api_key
from app.api.v1.schemas import (
    ChatCompletionChoice,
    ChatCompletionRequest,
    ChatCompletionResponse,
    ChatMessage,
    ModelCard,
    ModelList,
)
from app.core.observability import get_langfuse_handler

router = APIRouter(
    tags=["openai-compat"],
    dependencies=[Depends(require_backend_api_key)],
)

NEXTRIP_MODEL_ID = "nextrip"

_NODE_PROGRESS: dict[str, str] = {
    "supervisor": "Understanding your request…",
    "advisor": "Researching the destination…",
    "planner": "Looking for hotels and restaurants…",
    "flight_scout": "Searching flights…",
    "deal_finder": "Looking for flight deals…",
    "chart_analyst": "Drawing the chart…",
    "responder": "Writing your reply…",
}


def _message_text(content: str | list[Any] | None) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
            elif isinstance(block, str):
                parts.append(block)
        return "".join(parts)
    return str(content)


def _latest_user_message(messages: list[ChatMessage]) -> str:
    for message in reversed(messages):
        if message.role == "user":
            return _message_text(message.content)
    return ""


def _first_user_message(messages: list[ChatMessage]) -> str:
    for message in messages:
        if message.role == "user":
            return _message_text(message.content)
    return ""


def _is_open_webui_task(text: str) -> bool:
    """True for Open WebUI title/tags/follow-up/query prompts, not traveler chat."""
    return text.lstrip().startswith("### Task:") and "<chat_history>" in text


def _task_trace_metadata(
    *,
    session_id: str,
    user_id: str | None,
) -> dict[str, Any]:
    """Langfuse session metadata for an Open WebUI background task."""
    metadata: dict[str, Any] = {
        "langfuse_session_id": session_id,
        "langfuse_tags": ["nextrip", "open-webui", "task"],
    }
    if user_id:
        metadata["langfuse_user_id"] = user_id
    return metadata


async def _complete_open_webui_task(
    *,
    user_text: str,
    session_id: str,
    user_id: str | None,
) -> str:
    """Answer an Open WebUI task prompt with one model call and no graph state."""
    config: dict[str, Any] = {
        "metadata": _task_trace_metadata(session_id=session_id, user_id=user_id),
        "run_name": "open-webui-task",
        "tags": ["nextrip", "open-webui", "task"],
    }
    handler = get_langfuse_handler()
    if handler is not None:
        config["callbacks"] = [handler]

    response = await get_chat_model().ainvoke(
        [HumanMessage(content=user_text)],
        config=config,
    )
    content = response.content if hasattr(response, "content") else str(response)
    return _message_text(content)


def resolve_thread_id(
    *,
    x_chat_id: str | None,
    chat_id: str | None,
    messages: list[ChatMessage],
    user_id: str | None = None,
) -> str:
    """Resolve a stable LangGraph thread id for the conversation."""
    if x_chat_id:
        return x_chat_id
    if chat_id:
        return chat_id
    seed = f"{user_id or ''}:{_first_user_message(messages) or 'nextrip'}"
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:32]


def _build_run_config(
    *,
    thread_id: str,
    user_id: str | None,
    source: str = "open-webui",
) -> dict[str, Any]:
    """LangGraph config with optional Langfuse CallbackHandler + session metadata."""
    handler = get_langfuse_handler()
    channel = (source or "unknown").strip().lower() or "unknown"
    metadata: dict[str, Any] = {
        "langfuse_session_id": thread_id,
        "langfuse_tags": ["nextrip", channel],
    }
    if user_id:
        metadata["langfuse_user_id"] = user_id

    config: dict[str, Any] = {
        "configurable": {"thread_id": thread_id},
        "metadata": metadata,
        "run_name": "nextrip-turn",
    }
    if handler is not None:
        config["callbacks"] = [handler]
    return config


def _assistant_text_from_result(result: dict[str, Any]) -> str:
    messages = result.get("messages") or []
    for message in reversed(messages):
        if isinstance(message, AIMessage) and message.content:
            return _message_text(message.content)
    return "I couldn't produce a response."


def _tool_input_summary(name: str, tool_input: Any) -> str:
    """Human-readable one-liner for a tool call."""
    if not isinstance(tool_input, dict):
        text = str(tool_input).strip()
        return text[:120] if text else name

    if name == "destination_web_research":
        query = (
            tool_input.get("query")
            or tool_input.get("input")
            or next(iter(tool_input.values()), "")
        )
        return f"Searching the web: {str(query)[:100]}"

    if name == "search_hotels":
        query = tool_input.get("query", "")
        budget = tool_input.get("budget_per_night")
        budget_bit = f", budget ≤ {budget}/night" if budget is not None else ""
        return f"Searching hotels: {query}{budget_bit}"

    if name == "search_restaurants":
        query = tool_input.get("query", "")
        budget = tool_input.get("budget_per_person")
        budget_bit = f", budget ≤ {budget}/person" if budget is not None else ""
        return f"Searching restaurants: {query}{budget_bit}"

    if name == "search_flight_deals":
        departure = tool_input.get("departure", "?")
        count = tool_input.get("max_results")
        count_bit = f", top {count}" if count else ""
        return f"Searching flight deals from {departure}{count_bit}"

    if name == "search_flights":
        origin = tool_input.get("origin", "?")
        destination = tool_input.get("destination", "?")
        depart = tool_input.get("outbound_date", "?")
        ret = tool_input.get("return_date")
        route = f"{origin} → {destination} on {depart}"
        if ret:
            route += f", return {ret}"
        return f"Searching flights: {route}"

    if name.startswith("generate_") and name.endswith("_chart"):
        title = tool_input.get("title") or tool_input.get("name") or name
        return f"Generating chart: {title}"

    return f"Running {name}…"


def _tool_output_summary(name: str, output: Any) -> str:
    """Human-readable one-liner for a tool result."""
    data = output
    if hasattr(output, "content"):
        data = output.content
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except json.JSONDecodeError:
            return f"{name} finished."

    if isinstance(data, dict) and data.get("error"):
        return f"Search failed: {str(data['error'])[:100]}"

    if name == "destination_web_research":
        if isinstance(data, list):
            return f"Got {len(data)} web results"
        if isinstance(data, dict):
            results = data.get("results") or data.get("organic_results")
            if isinstance(results, list):
                return f"Got {len(results)} web results"
        return "Web research finished"

    if name in {"search_hotels", "search_restaurants"}:
        kind = "hotels" if name == "search_hotels" else "restaurants"
        if isinstance(data, list):
            return f"Found {len(data)} {kind}"
        return f"{kind.capitalize()} search finished"

    if name == "search_flight_deals" and isinstance(data, dict):
        status = data.get("status")
        if status == "missing_parameters":
            missing = data.get("missing") or []
            return f"Need more deal details: {', '.join(missing)}"
        if status == "invalid_airport":
            return "Departure airport not recognized"
        deals = data.get("deals") or []
        best = data.get("best_price")
        currency = data.get("currency") or "EUR"
        if best is not None:
            return f"Found {len(deals)} deals, best {best} {currency}"
        if isinstance(deals, list):
            return f"Found {len(deals)} flight deals"
        return "Flight deals search finished"

    if name == "search_flights" and isinstance(data, dict):
        if data.get("status") == "missing_parameters":
            missing = data.get("missing") or []
            return f"Need more flight details: {', '.join(missing)}"
        options = data.get("options") or []
        best = data.get("best_price")
        currency = data.get("currency") or ""
        parts: list[str] = []
        if best is not None:
            parts.append(f"Best fare {best} {currency}".strip())
        elif isinstance(options, list):
            parts.append(f"Found {len(options)} flight options")
        insights = data.get("price_insights")
        if isinstance(insights, dict) and insights.get("price_history"):
            parts.append("price history available")
        return ", ".join(parts) if parts else "Flight search finished"

    if name.startswith("generate_") and name.endswith("_chart"):
        url = None
        if isinstance(data, dict):
            url = data.get("resultObj") or data.get("url") or data.get("image_url")
        elif isinstance(data, str) and data.startswith("http"):
            url = data
        return f"Chart ready: {url}" if url else "Chart generated"

    return f"{name} finished"


def _progress_line(event: dict[str, Any]) -> str | None:
    """Map a LangGraph astream_events event to a think-block progress line."""
    kind = event.get("event")
    name = event.get("name") or ""
    metadata = event.get("metadata") or {}

    if kind == "on_chain_start":
        # Only emit for the LangGraph node itself, not nested runnables.
        if name and name == metadata.get("langgraph_node"):
            return _NODE_PROGRESS.get(name)
        return None

    if kind == "on_tool_start":
        tool_input = (event.get("data") or {}).get("input")
        return _tool_input_summary(name, tool_input)

    if kind == "on_tool_end":
        tool_output = (event.get("data") or {}).get("output")
        return _tool_output_summary(name, tool_output)

    return None


def _token_text(chunk: Any) -> str:
    """Extract text from an on_chat_model_stream chunk."""
    if chunk is None:
        return ""
    content = getattr(chunk, "content", None)
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
            elif isinstance(block, str):
                parts.append(block)
        return "".join(parts)
    return ""


@router.get("/models", response_model=ModelList)
async def list_models() -> ModelList:
    """Advertise the NexTrip agent as an OpenAI model."""
    return ModelList(data=[ModelCard(id=NEXTRIP_MODEL_ID)])


@router.post("/chat/completions")
async def chat_completions(
    body: ChatCompletionRequest,
    request: Request,
    x_chat_id: str | None = Header(default=None, alias="x-chat-id"),
    x_user_id: str | None = Header(default=None, alias="x-user-id"),
    x_source: str | None = Header(default=None, alias="x-source"),
    x_openwebui_chat_id: str | None = Header(
        default=None, alias="X-OpenWebUI-Chat-Id"
    ),
    x_openwebui_user_id: str | None = Header(
        default=None, alias="X-OpenWebUI-User-Id"
    ),
):
    """Run one NexTrip turn; stream SSE when stream=true."""
    user_text = _latest_user_message(body.messages)
    if not user_text:
        user_text = "Hello"

    user_id = x_user_id or x_openwebui_user_id
    source = x_source or "open-webui"
    thread_id = resolve_thread_id(
        x_chat_id=x_chat_id or x_openwebui_chat_id,
        chat_id=body.chat_id,
        messages=body.messages,
        user_id=user_id,
    )
    completion_id = f"chatcmpl-{uuid.uuid4().hex[:24]}"
    created = int(time.time())
    model = body.model or NEXTRIP_MODEL_ID

    logger.info(
        "chat.completions thread_id={} stream={} chars={} user_id={} source={}",
        thread_id,
        body.stream,
        len(user_text),
        user_id,
        source,
    )

    if source.strip().lower() == "open-webui" and _is_open_webui_task(user_text):
        logger.info(
            "open-webui task session_id={} stream={} chars={}",
            thread_id,
            body.stream,
            len(user_text),
        )
        try:
            text = await _complete_open_webui_task(
                user_text=user_text,
                session_id=thread_id,
                user_id=user_id,
            )
        except Exception:
            logger.exception("Open WebUI task completion failed")
            raise HTTPException(
                status_code=502,
                detail="Open WebUI task completion failed",
            ) from None
        if body.stream:
            return StreamingResponse(
                _stream_task_completion(
                    text=text,
                    completion_id=completion_id,
                    created=created,
                    model=model,
                ),
                media_type="text/event-stream",
            )
        return ChatCompletionResponse(
            id=completion_id,
            created=created,
            model=model,
            choices=[
                ChatCompletionChoice(
                    message=ChatMessage(role="assistant", content=text),
                    finish_reason="stop",
                )
            ],
        )

    graph = get_compiled_graph(request)
    config = _build_run_config(
        thread_id=thread_id,
        user_id=user_id,
        source=source,
    )

    if body.stream:
        return StreamingResponse(
            _stream_completion(
                graph=graph,
                user_text=user_text,
                config=config,
                completion_id=completion_id,
                created=created,
                model=model,
            ),
            media_type="text/event-stream",
        )

    result = await graph.ainvoke(
        {"messages": [HumanMessage(content=user_text)]},
        config=config,
    )
    text = _assistant_text_from_result(result)
    return ChatCompletionResponse(
        id=completion_id,
        created=created,
        model=model,
        choices=[
            ChatCompletionChoice(
                message=ChatMessage(role="assistant", content=text),
                finish_reason="stop",
            )
        ],
    )


async def _stream_task_completion(
    *,
    text: str,
    completion_id: str,
    created: int,
    model: str,
) -> AsyncIterator[str]:
    """Stream an Open WebUI task reply as one content chunk, with no think block."""

    def _chunk(delta: dict[str, Any], finish_reason: str | None = None) -> str:
        payload = {
            "id": completion_id,
            "object": "chat.completion.chunk",
            "created": created,
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "delta": delta,
                    "finish_reason": finish_reason,
                }
            ],
        }
        return f"data: {json.dumps(payload)}\n\n"

    yield _chunk({"role": "assistant", "content": ""})
    yield _chunk({"content": text})
    yield _chunk({}, finish_reason="stop")
    yield "data: [DONE]\n\n"


async def _stream_completion(
    *,
    graph: Any,
    user_text: str,
    config: dict[str, Any],
    completion_id: str,
    created: int,
    model: str,
) -> AsyncIterator[str]:
    """Stream think-block progress, then token-by-token final reply."""

    def _chunk(delta: dict[str, Any], finish_reason: str | None = None) -> str:
        payload = {
            "id": completion_id,
            "object": "chat.completion.chunk",
            "created": created,
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "delta": delta,
                    "finish_reason": finish_reason,
                }
            ],
        }
        return f"data: {json.dumps(payload)}\n\n"

    yield _chunk({"role": "assistant", "content": ""})
    yield _chunk({"content": "<think>\n"})

    think_open = True
    saw_responder_tokens = False
    seen_node_starts: set[str] = set()

    try:
        async for event in graph.astream_events(
            {"messages": [HumanMessage(content=user_text)]},
            config=config,
            version="v2",
        ):
            kind = event.get("event")
            tags = event.get("tags") or []

            if kind == "on_chat_model_stream" and "nextrip_responder" in tags:
                token = _token_text((event.get("data") or {}).get("chunk"))
                if not token:
                    continue
                if think_open:
                    yield _chunk({"content": "\n</think>\n\n"})
                    think_open = False
                saw_responder_tokens = True
                yield _chunk({"content": token})
                continue

            line = _progress_line(event)
            if not line or not think_open:
                continue

            # Deduplicate node-start progress (nested starts can repeat).
            if kind == "on_chain_start":
                node = event.get("name") or ""
                if node in seen_node_starts:
                    continue
                seen_node_starts.add(node)

            yield _chunk({"content": f"- {line}\n"})

        if not saw_responder_tokens:
            # Supervisor error path (or other END without responder): close
            # the think block and emit the last assistant message from state.
            if think_open:
                yield _chunk({"content": "\n</think>\n\n"})
                think_open = False
            text = ""
            try:
                snapshot = await graph.aget_state(config)
                values = snapshot.values if snapshot else {}
                text = _assistant_text_from_result(values or {})
            except Exception:
                logger.exception("Failed to read graph state after stream")
            if not text:
                text = "I couldn't produce a response."
            yield _chunk({"content": text})

    except Exception:
        logger.exception("Streaming graph invoke failed")
        if think_open:
            yield _chunk({"content": "\n</think>\n\n"})
            think_open = False
        yield _chunk(
            {"content": "Sorry, something went wrong while planning your trip."}
        )

    yield _chunk({}, finish_reason="stop")
    yield "data: [DONE]\n\n"
