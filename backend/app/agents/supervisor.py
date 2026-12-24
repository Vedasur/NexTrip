"""Supervisor / orchestrator node — classifies and routes to specialists."""

from __future__ import annotations

from typing import Literal

from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END
from langgraph.types import Command
from loguru import logger

from app.agents.llm import get_chat_model
from app.agents.prompts import load_supervisor_prompt
from app.agents.schemas import RouterDecision
from app.agents.state import TripState, state_snapshot


async def supervisor_node(
    state: TripState,
    config: RunnableConfig,
) -> Command[
    Literal[
        "advisor",
        "planner",
        "flight_scout",
        "deal_finder",
        "chart_analyst",
        "responder",
        "__end__",
    ]
]:
    """Classify the latest user intent and route to a specialist or finish."""
    template = load_supervisor_prompt()
    model = get_chat_model().with_structured_output(RouterDecision)
    chain = template | model

    try:
        decision: RouterDecision = await chain.ainvoke(  # type: ignore[assignment]
            {
                "messages": list(state.get("messages") or []),
                "trip_state": state_snapshot(state),
                "advisor_brief": str(state.get("advisor_brief")),
                "stay_plan": str(state.get("stay_plan")),
                "flight_search": str(state.get("flight_search")),
                # Legacy alias: older Langfuse prompts still use {{flight_watch}}.
                "flight_watch": str(state.get("flight_search")),
                "flight_deals": str(state.get("flight_deals")),
                "charts": str(state.get("charts")),
            },
            config=config,
        )
    except Exception:
        logger.exception("Supervisor routing failed")
        return Command(
            update={
                "messages": [
                    AIMessage(
                        content=(
                            "I hit a routing issue. Tell me whether you want "
                            "destination advice, hotels/restaurants, flights, "
                            "deals, or a chart."
                        )
                    )
                ]
            },
            goto=END,
        )

    updates: dict = {
        "next_agent": decision.next_agent,
        "task_brief": decision.reasoning,
    }
    if decision.origin:
        previous_origin = (state.get("origin") or "").strip()
        if (
            previous_origin
            and decision.origin.strip().casefold() != previous_origin.casefold()
            and not decision.origin_airport
        ):
            # A new departure city must not reuse the previous city's airport codes.
            updates["origin_airport"] = None
        updates["origin"] = decision.origin
    if decision.destination:
        updates["destination"] = decision.destination
    if decision.origin_airport:
        updates["origin_airport"] = decision.origin_airport
    if decision.destination_airport:
        updates["destination_airport"] = decision.destination_airport
    if decision.depart_date:
        updates["depart_date"] = decision.depart_date
    if decision.return_date:
        updates["return_date"] = decision.return_date
    if decision.trip_type:
        updates["trip_type"] = decision.trip_type
    if decision.travel_class:
        updates["travel_class"] = decision.travel_class
    if decision.stops:
        updates["stops"] = decision.stops
    if decision.max_results is not None:
        updates["max_results"] = decision.max_results
    if decision.deals_count is not None:
        updates["deals_count"] = decision.deals_count
    if decision.travelers is not None:
        updates["travelers"] = decision.travelers
    if decision.budget_total is not None:
        updates["budget_total"] = decision.budget_total
    if decision.currency:
        updates["currency"] = decision.currency

    if decision.next_agent == "finish":
        return Command(update=updates, goto="responder")

    return Command(update=updates, goto=decision.next_agent)
