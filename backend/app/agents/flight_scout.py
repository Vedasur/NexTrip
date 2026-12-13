"""Flight Scout specialist — search flights and register price watches."""

from __future__ import annotations

from typing import Any, Literal

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.prebuilt import create_react_agent
from langgraph.types import Command
from loguru import logger

from app.agents.llm import get_chat_model
from app.agents.prompts import load_flight_scout_prompt
from app.agents.schemas import FlightWatchSummary
from app.agents.state import TripState
from app.tools.flights import get_flight_tools


def build_flight_scout_agent():
    """Compile the Flight Scout react agent with a Langfuse-backed prompt."""
    return create_react_agent(
        model=get_chat_model(),
        tools=get_flight_tools(),
        prompt=load_flight_scout_prompt(),
        response_format=FlightWatchSummary,
        name="flight_scout",
    )


async def flight_scout_node(
    state: TripState,
    config: RunnableConfig,
) -> Command[Literal["supervisor"]]:
    """Run Flight Scout and write FlightWatchSummary into shared trip state."""
    origin = state.get("origin") or "ORIGIN"
    destination = state.get("destination") or "DEST"
    depart = state.get("depart_date") or "YYYY-MM-DD"
    return_date = state.get("return_date")
    currency = state.get("currency") or "USD"
    travelers = state.get("travelers") or 1
    trip_type = "round-trip" if return_date else "one-way"
    thread_id = (config.get("configurable") or {}).get("thread_id")

    task = state.get("task_brief") or (
        f"Scout flights {origin} -> {destination} departing {depart}"
        + (f", returning {return_date}" if return_date else "")
        + f". trip_type={trip_type}, adults={travelers}, currency={currency}. "
        "Register the route for daily price tracking."
    )
    if thread_id:
        task += f" Pass thread_id={thread_id} to scout_flights."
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
                        content="I couldn't complete flight scouting right now."
                    )
                ]
            },
            goto="supervisor",
        )

    watch = result.get("structured_response")
    watch_data: dict[str, Any] | None = None
    summary = "Flight scouting completed."
    if isinstance(watch, FlightWatchSummary):
        watch_data = watch.model_dump()
        summary = watch.note or (
            f"Tracked {watch.origin}->{watch.destination}; "
            f"best price {watch.best_price} {watch.currency}. "
            f"watch_id={watch.tracked_flight_id}"
        )
    elif isinstance(watch, dict):
        watch_data = watch
        summary = watch.get("note") or "Flight watch registered."

    updates: dict[str, Any] = {
        "flight_watch": watch_data,
        "messages": [AIMessage(content=summary, name="flight_scout")],
    }
    if watch_data:
        if watch_data.get("origin"):
            updates["origin"] = watch_data["origin"]
        if watch_data.get("destination"):
            updates["destination"] = watch_data["destination"]
        if watch_data.get("depart_date"):
            updates["depart_date"] = watch_data["depart_date"]
        if watch_data.get("return_date"):
            updates["return_date"] = watch_data["return_date"]
        if watch_data.get("currency"):
            updates["currency"] = watch_data["currency"]

    return Command(update=updates, goto="supervisor")
