"""Responder node — streams the final plain-text reply to the traveler."""

from __future__ import annotations

from typing import Literal

from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END
from langgraph.types import Command
from loguru import logger

from app.agents.llm import get_chat_model
from app.agents.prompts import load_responder_prompt
from app.agents.state import TripState, state_snapshot


async def responder_node(
    state: TripState,
    config: RunnableConfig,
) -> Command[Literal["__end__"]]:
    """Write the final user-facing reply from trip state + the supervisor brief."""
    template = load_responder_prompt()
    model = get_chat_model().with_config(tags=["nextrip_responder"])
    chain = template | model

    try:
        response = await chain.ainvoke(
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
                "reply_brief": state.get("task_brief") or "",
            },
            config=config,
        )
    except Exception:
        logger.exception("Responder failed")
        return Command(
            update={
                "messages": [
                    AIMessage(
                        content=(
                            "I had trouble writing a reply. Tell me whether you want "
                            "destination advice, hotels/restaurants, flights, deals, "
                            "or a chart."
                        ),
                        name="responder",
                    )
                ]
            },
            goto=END,
        )

    content = response.content if hasattr(response, "content") else str(response)
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
            elif isinstance(block, str):
                parts.append(block)
        content = "".join(parts)
    text = str(content).strip() or (
        "Tell me a destination (and optionally dates, budget, and origin "
        "airport) and I can advise, plan stays, scout flights, find deals, "
        "or chart prices."
    )
    return Command(
        update={"messages": [AIMessage(content=text, name="responder")]},
        goto=END,
    )
