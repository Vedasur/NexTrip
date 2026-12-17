"""Chart Analyst specialist — render flight data as AntV MCP chart images."""

from __future__ import annotations

import json
from typing import Any, Literal

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.prebuilt import create_react_agent
from langgraph.types import Command
from loguru import logger

from app.agents.llm import get_chat_model
from app.agents.prompts import load_chart_analyst_prompt
from app.agents.schemas import ChartGallery
from app.agents.state import TripState
from app.tools.charts import get_chart_tools


async def build_chart_analyst_agent():
    """Compile the Chart Analyst react agent with MCP chart tools."""
    tools = await get_chart_tools()
    return create_react_agent(
        model=get_chat_model(),
        tools=tools,
        prompt=load_chart_analyst_prompt(),
        response_format=ChartGallery,
        name="chart_analyst",
    )


async def chart_analyst_node(
    state: TripState,
    config: RunnableConfig,
) -> Command[Literal["supervisor"]]:
    """Run Chart Analyst and write chart image URLs into shared trip state."""
    flight_search = state.get("flight_search") or {}
    task = state.get("task_brief") or (
        "Create charts from the latest flight search data "
        "(price history and/or fare comparisons)."
    )
    payload = {
        "task": task,
        "flight_search": flight_search,
        "existing_charts": state.get("charts") or [],
    }
    user_message = (
        "Use the AntV chart tools to visualize the data below. "
        "Return ChartGallery with image URLs from the tools.\n\n"
        f"{json.dumps(payload, default=str)}"
    )

    try:
        available = await get_chart_tools()
        if not available:
            return Command(
                update={
                    "charts": [],
                    "messages": [
                        AIMessage(
                            content=(
                                "Chart tools are unavailable right now; "
                                "could not generate visualizations."
                            ),
                            name="chart_analyst",
                        )
                    ],
                },
                goto="supervisor",
            )
        agent = await build_chart_analyst_agent()
        result = await agent.ainvoke(
            {"messages": [HumanMessage(content=user_message)]},
            config=config,
        )
    except Exception:
        logger.exception("Chart Analyst agent failed")
        return Command(
            update={
                "messages": [
                    AIMessage(
                        content="I couldn't generate charts right now.",
                        name="chart_analyst",
                    )
                ]
            },
            goto="supervisor",
        )

    gallery = result.get("structured_response")
    charts_data: list[dict[str, Any]] = []
    summary = "Chart generation completed."
    if isinstance(gallery, ChartGallery):
        charts_data = [c.model_dump() for c in gallery.charts]
        summary = gallery.note or (
            f"Generated {len(charts_data)} chart(s)."
            if charts_data
            else "No charts were generated."
        )
    elif isinstance(gallery, dict):
        charts_data = list(gallery.get("charts") or [])
        summary = gallery.get("note") or "Chart generation finished."

    return Command(
        update={
            "charts": charts_data,
            "messages": [AIMessage(content=summary, name="chart_analyst")],
        },
        goto="supervisor",
    )
