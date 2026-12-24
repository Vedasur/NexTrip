"""Advisor specialist — destination research via Tavily."""

from __future__ import annotations

from typing import Any, Literal

from langchain.agents import create_agent
from langchain.agents.structured_output import ProviderStrategy
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.types import Command
from loguru import logger

from app.agents.llm import get_chat_model
from app.agents.prompts import load_advisor_prompt
from app.agents.schemas import DestinationBrief
from app.agents.state import TripState
from app.tools.web_research import build_web_research_tool


def build_advisor_agent():
    """Compile the Advisor agent with a Langfuse-backed prompt."""
    system_prompt, metadata = load_advisor_prompt()
    return create_agent(
        model=get_chat_model(),
        tools=[build_web_research_tool()],
        system_prompt=system_prompt,
        response_format=ProviderStrategy(DestinationBrief, strict=True),
        name="advisor",
    ).with_config(metadata=metadata)


async def advisor_node(
    state: TripState,
    config: RunnableConfig,
) -> Command[Literal["supervisor"]]:
    """Run Advisor and write DestinationBrief into shared trip state."""
    destination = state.get("destination") or "the destination discussed"
    task = state.get("task_brief") or (
        f"Produce a full destination advisory brief for {destination}."
    )
    agent = build_advisor_agent()
    try:
        result = await agent.ainvoke(
            {"messages": [HumanMessage(content=task)]},
            config=config,
        )
    except Exception:
        logger.exception("Advisor agent failed")
        return Command(
            update={
                "messages": [
                    AIMessage(
                        content="I couldn't complete destination research right now."
                    )
                ]
            },
            goto="supervisor",
        )

    brief = result.get("structured_response")
    brief_data: dict[str, Any] | None = None
    summary = "Destination research completed."
    if isinstance(brief, DestinationBrief):
        brief_data = brief.model_dump()
        summary = (
            f"Advisor brief for {brief.destination}: best time "
            f"{brief.best_time_to_visit}; budget {brief.mean_budget_per_day}; "
            f"duration {brief.recommended_duration_days}."
        )

    return Command(
        update={
            "advisor_brief": brief_data,
            "destination": (brief_data or {}).get("destination")
            or state.get("destination"),
            "messages": [AIMessage(content=summary, name="advisor")],
        },
        goto="supervisor",
    )
