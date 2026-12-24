"""Flight Scout specialist — search flights via SerpApi Google Flights."""

from __future__ import annotations

import json
from typing import Any, Literal

from langchain.agents import create_agent
from langchain.agents.structured_output import ProviderStrategy
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.types import Command
from loguru import logger

from app.agents.llm import get_chat_model
from app.agents.prompts import load_flight_scout_prompt
from app.agents.schemas import FlightSearchResult
from app.agents.state import TripState
from app.tools.flights import get_flight_tools


def _last_search_flights_result(messages: list[Any]) -> dict[str, Any] | None:
    """Return the parsed payload of the latest search_flights ToolMessage."""
    for message in reversed(messages):
        if not isinstance(message, ToolMessage) or message.name != "search_flights":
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
            logger.warning("search_flights ToolMessage was not valid JSON")
            return None
        return data if isinstance(data, dict) else None
    return None


def _merge_tool_result(search_data: dict[str, Any], raw: dict[str, Any]) -> dict[str, Any]:
    """Overlay authoritative tool data (options, price insights) onto the summary."""
    merged = dict(search_data)
    for key in (
        "origin",
        "destination",
        "outbound_date",
        "return_date",
        "trip_type",
        "travel_class",
        "currency",
        "best_price",
    ):
        if raw.get(key) is not None:
            merged[key] = raw[key]
    merged["options"] = [
        {
            "airline": o.get("airline") or "unknown",
            "price": o.get("price"),
            "stops": o.get("stops"),
            "duration_minutes": o.get("total_duration_minutes"),
            "departure_time": o.get("departure_time"),
            "arrival_time": o.get("arrival_time"),
            "flight_numbers": o.get("flight_numbers") or [],
        }
        for o in raw.get("options") or []
    ]
    if raw.get("price_insights"):
        merged["price_insights"] = raw["price_insights"]
    merged["missing_params"] = []
    # Successful search clears pending airport picker state.
    merged["airport_choices"] = []
    return merged


def build_flight_scout_agent():
    """Compile the Flight Scout agent with a Langfuse-backed prompt."""
    system_prompt, metadata = load_flight_scout_prompt()
    return create_agent(
        model=get_chat_model(),
        tools=get_flight_tools(),
        system_prompt=system_prompt,
        response_format=ProviderStrategy(FlightSearchResult, strict=True),
        name="flight_scout",
    ).with_config(metadata=metadata)


async def flight_scout_node(
    state: TripState,
    config: RunnableConfig,
) -> Command[Literal["supervisor"]]:
    """Run Flight Scout and write FlightSearchResult into shared trip state."""
    origin = state.get("origin") or "ORIGIN"
    destination = state.get("destination") or "DEST"
    origin_airport = state.get("origin_airport")
    destination_airport = state.get("destination_airport")
    depart = state.get("depart_date") or "YYYY-MM-DD"
    return_date = state.get("return_date")
    currency = state.get("currency") or "USD"
    travelers = state.get("travelers") or 1
    trip_type = state.get("trip_type") or (
        "round-trip" if return_date else "one-way"
    )
    travel_class = state.get("travel_class") or "economy"
    stops = state.get("stops") or "any"
    max_results = state.get("max_results")

    task = state.get("task_brief") or (
        f"Search flights {origin} -> {destination} departing {depart}"
        + (f", returning {return_date}" if return_date else "")
        + f". trip_type={trip_type}, travel_class={travel_class}, "
        f"stops={stops}, adults={travelers}, currency={currency}"
        + (f", max_results={max_results}" if max_results else "")
        + (
            f", origin_airport={origin_airport}"
            if origin_airport
            else ""
        )
        + (
            f", destination_airport={destination_airport}"
            if destination_airport
            else ""
        )
        + ". Resolve city/airport names with resolve_airport before "
        "search_flights unless origin_airport/destination_airport are set."
    )
    agent = build_flight_scout_agent()
    try:
        result = await agent.ainvoke(
            {"messages": [HumanMessage(content=task)]},
            config=config,
        )
    except Exception:
        logger.exception("Flight Scout agent failed")
        return Command(
            update={
                "messages": [
                    AIMessage(
                        content="I couldn't complete flight search right now."
                    )
                ]
            },
            goto="supervisor",
        )

    search = result.get("structured_response")
    search_data: dict[str, Any] | None = None
    summary = "Flight search completed."
    if isinstance(search, FlightSearchResult):
        search_data = search.model_dump()
        if search.missing_params:
            summary = search.note or (
                "Missing flight parameters: "
                + ", ".join(search.missing_params)
            )
        else:
            summary = search.note or (
                f"Found flights {search.origin}->{search.destination}; "
                f"best price {search.best_price} {search.currency}."
            )
    elif isinstance(search, dict):
        search_data = search
        summary = search.get("note") or "Flight search finished."

    # The LLM tends to drop or truncate long arrays (e.g. ~60 price_history
    # points) when re-typing them into structured output, so prefer the raw
    # tool result for the numeric data.
    raw = _last_search_flights_result(result.get("messages") or [])
    if raw and raw.get("status") == "ok":
        search_data = _merge_tool_result(search_data or {}, raw)
        if not summary or summary == "Flight search completed.":
            summary = (
                f"Found flights {raw.get('origin')}->{raw.get('destination')}; "
                f"best price {raw.get('best_price')} {raw.get('currency')}."
            )

    updates: dict[str, Any] = {
        "flight_search": search_data,
        "messages": [AIMessage(content=summary, name="flight_scout")],
    }
    if search_data:
        # Keep human-readable origin/destination; store codes separately.
        if search_data.get("origin") and not search_data.get("airport_choices"):
            updates["origin_airport"] = search_data["origin"]
        if search_data.get("destination") and not search_data.get(
            "airport_choices"
        ):
            updates["destination_airport"] = search_data["destination"]
        if search_data.get("outbound_date"):
            updates["depart_date"] = search_data["outbound_date"]
        if search_data.get("return_date"):
            updates["return_date"] = search_data["return_date"]
        if search_data.get("trip_type"):
            updates["trip_type"] = search_data["trip_type"]
        if search_data.get("travel_class"):
            updates["travel_class"] = search_data["travel_class"]
        if search_data.get("currency"):
            updates["currency"] = search_data["currency"]

    return Command(update=updates, goto="supervisor")
