"""Vacation Planner specialist — hotels & restaurants via TripAdvisor/SerpApi."""

from __future__ import annotations

from typing import Any, Literal

from langchain.agents import create_agent
from langchain.agents.structured_output import ProviderStrategy
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.types import Command
from loguru import logger

from app.agents.llm import get_chat_model
from app.agents.prompts import load_planner_prompt
from app.agents.schemas import StayPlan
from app.agents.state import TripState
from app.core.config import get_settings
from app.tools.tripadvisor import get_planner_tools


def build_planner_agent():
    """Compile the Vacation Planner agent with a Langfuse-backed prompt."""
    system_prompt, metadata = load_planner_prompt()
    return create_agent(
        model=get_chat_model(),
        tools=get_planner_tools(),
        system_prompt=system_prompt,
        response_format=ProviderStrategy(StayPlan, strict=True),
        name="planner",
    ).with_config(metadata=metadata)


async def planner_node(
    state: TripState,
    config: RunnableConfig,
) -> Command[Literal["supervisor"]]:
    """Run Vacation Planner and write StayPlan into shared trip state."""
    destination = state.get("destination") or "the destination discussed"
    budget = state.get("budget_total")
    currency = state.get("currency") or get_settings().flight_default_currency
    travelers = state.get("travelers") or 1
    budget_hint = (
        f"Total trip budget about {budget} {currency} for {travelers} traveler(s)."
        if budget is not None
        else "No hard total budget; prefer strong value for money."
    )
    task = state.get("task_brief") or (
        f"Plan hotels and restaurants for {destination}. {budget_hint} "
        "Return top picks ranked by rating within budget."
    )
    agent = build_planner_agent()
    try:
        result = await agent.ainvoke(
            {"messages": [HumanMessage(content=task)]},
            config=config,
        )
    except Exception:
        logger.exception("Planner agent failed")
        return Command(
            update={
                "messages": [
                    AIMessage(
                        content="I couldn't complete hotel/restaurant planning right now."
                    )
                ]
            },
            goto="supervisor",
        )

    plan = result.get("structured_response")
    plan_data: dict[str, Any] | None = None
    summary = "Stay plan completed."
    if isinstance(plan, StayPlan):
        plan_data = plan.model_dump()
        summary = plan.summary or (
            f"Found {len(plan.hotels)} hotels and {len(plan.restaurants)} "
            f"restaurants for {plan.destination}."
        )
    elif isinstance(plan, dict):
        plan_data = plan
        summary = plan.get("summary") or "Stay plan ready."

    return Command(
        update={
            "stay_plan": plan_data,
            "destination": (plan_data or {}).get("destination")
            or state.get("destination"),
            "messages": [AIMessage(content=summary, name="planner")],
        },
        goto="supervisor",
    )
