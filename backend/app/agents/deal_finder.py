"""Deal Finder specialist — discounted flights via SerpApi Google Flights Deals."""

from __future__ import annotations

from typing import Any, Literal

from langchain.agents import create_agent
from langchain.agents.structured_output import ProviderStrategy
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.types import Command
from loguru import logger

from app.agents.llm import get_chat_model
from app.agents.prompts import load_deal_finder_prompt
from app.agents.schemas import FlightDealsResult
from app.agents.state import TripState
from app.agents.tool_results import last_tool_result
from app.core.config import get_settings
from app.tools.flight_deals import DEALS_CURRENCY, get_deal_tools


def _merge_tool_result(
    deals_data: dict[str, Any], raw: dict[str, Any]
) -> dict[str, Any]:
    """Overlay authoritative tool deals onto the structured summary."""
    merged = dict(deals_data)
    for key in (
        "departure",
        "currency",
        "outbound_date",
        "return_date",
        "trip_type",
        "travel_class",
        "requested_count",
        "found_count",
        "best_price",
        "note",
    ):
        if raw.get(key) is not None:
            merged[key] = raw[key]
    merged["currency"] = DEALS_CURRENCY
    merged["deals"] = [
        {
            "destination": deal.get("destination") or "",
            "country": deal.get("country") or "",
            "price": deal.get("price"),
            "currency": DEALS_CURRENCY,
            "average_price": deal.get("average_price"),
            "discount_percentage": deal.get("discount_percentage"),
            "outbound_date": deal.get("outbound_date"),
            "return_date": deal.get("return_date"),
            "departure_airport": deal.get("departure_airport"),
            "arrival_airport": deal.get("arrival_airport"),
            "airline": deal.get("airline"),
            "stops": deal.get("stops"),
            "duration_minutes": deal.get("duration_minutes"),
            "description": deal.get("description"),
            "highlights": deal.get("highlights"),
            "flight_link": deal.get("flight_link"),
        }
        for deal in raw.get("deals") or []
        if deal.get("price") is not None
    ]
    merged["found_count"] = len(merged["deals"])
    merged["missing_params"] = []
    merged["airport_choices"] = []
    return merged


def build_deal_finder_agent():
    """Compile the Deal Finder agent with a Langfuse-backed prompt."""
    system_prompt, metadata = load_deal_finder_prompt()
    return create_agent(
        model=get_chat_model(),
        tools=get_deal_tools(),
        system_prompt=system_prompt,
        response_format=ProviderStrategy(FlightDealsResult, strict=True),
        name="deal_finder",
    ).with_config(metadata=metadata)


async def deal_finder_node(
    state: TripState,
    config: RunnableConfig,
) -> Command[Literal["supervisor"]]:
    """Run Deal Finder and write FlightDealsResult into shared trip state."""
    origin = state.get("origin") or "ORIGIN"
    origin_airport = state.get("origin_airport")
    deals_count = state.get("deals_count")
    default_count = get_settings().flight_deals_default_results

    task = state.get("task_brief") or (
        f"Find flight deals departing from {origin}. "
        f"Return the top {deals_count or default_count} deals in EUR."
        + (
            f" origin_airport={origin_airport}."
            if origin_airport
            else " Resolve the departure city or airport with resolve_airport "
            "before search_flight_deals unless origin_airport is set."
        )
    )
    agent = build_deal_finder_agent()
    try:
        result = await agent.ainvoke(
            {"messages": [HumanMessage(content=task)]},
            config=config,
        )
    except Exception:
        logger.exception("Deal Finder agent failed")
        return Command(
            update={
                "messages": [
                    AIMessage(
                        content="I couldn't complete the flight deals search right now."
                    )
                ]
            },
            goto="supervisor",
        )

    payload = result.get("structured_response")
    deals_data: dict[str, Any] | None = None
    summary = "Flight deals search completed."
    if isinstance(payload, FlightDealsResult):
        deals_data = payload.model_dump()
        if payload.missing_params:
            summary = payload.note or (
                "Missing deal search details: " + ", ".join(payload.missing_params)
            )
        else:
            summary = payload.note or (
                f"Found {payload.found_count} flight deal(s) from "
                f"{payload.departure}; best price {payload.best_price} "
                f"{payload.currency}."
            )
    elif isinstance(payload, dict):
        deals_data = payload
        summary = payload.get("note") or "Flight deals search finished."

    raw = last_tool_result(result.get("messages") or [], "search_flight_deals")
    if raw and raw.get("status") == "ok":
        deals_data = _merge_tool_result(deals_data or {}, raw)
        if not summary or summary == "Flight deals search completed.":
            summary = (
                f"Found {raw.get('found_count')} flight deal(s) from "
                f"{raw.get('departure')}; best price {raw.get('best_price')} "
                f"{raw.get('currency')}."
            )
    elif raw and raw.get("status") in {
        "no_results",
        "missing_parameters",
        "invalid_airport",
        "invalid_parameters",
        "error",
    }:
        deals_data = {
            **(deals_data or {}),
            "deals": [],
            "currency": DEALS_CURRENCY,
            "found_count": 0,
            "best_price": None,
            "note": (deals_data or {}).get("note")
            or raw.get("question")
            or raw.get("note")
            or raw.get("error")
            or "The deals search did not return results.",
        }
        if raw.get("missing"):
            deals_data["missing_params"] = list(raw["missing"])
        summary = deals_data.get("note") or summary

    if deals_data:
        deals_data["currency"] = DEALS_CURRENCY

    updates: dict[str, Any] = {
        "flight_deals": deals_data,
        "currency": DEALS_CURRENCY,
        "messages": [AIMessage(content=summary, name="deal_finder")],
    }
    if deals_data and deals_data.get("departure") and not deals_data.get(
        "airport_choices"
    ):
        updates["origin_airport"] = deals_data["departure"]

    return Command(update=updates, goto="supervisor")
