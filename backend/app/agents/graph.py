"""Assemble and compile the NexTrip supervisor graph."""

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import START, StateGraph
from loguru import logger

from app.agents.advisor import advisor_node
from app.agents.chart_analyst import chart_analyst_node
from app.agents.deal_finder import deal_finder_node
from app.agents.flight_scout import flight_scout_node
from app.agents.planner import planner_node
from app.agents.responder import responder_node
from app.agents.state import TripState
from app.agents.supervisor import supervisor_node

_compiled_graph = None


def build_graph(checkpointer: BaseCheckpointSaver | None = None):
    """Create the supervisor → specialists → responder LangGraph."""
    builder = StateGraph(TripState)
    builder.add_node("supervisor", supervisor_node)
    builder.add_node("advisor", advisor_node)
    builder.add_node("planner", planner_node)
    builder.add_node("flight_scout", flight_scout_node)
    builder.add_node("deal_finder", deal_finder_node)
    builder.add_node("chart_analyst", chart_analyst_node)
    builder.add_node("responder", responder_node)

    builder.add_edge(START, "supervisor")
    # Specialists, supervisor, and responder route via Command(goto=...);
    # do not also add_edge from those nodes (Command + static edges must not
    # be mixed).

    return builder.compile(checkpointer=checkpointer)


def get_graph(checkpointer: BaseCheckpointSaver | None = None):
    """Return a process-wide compiled graph (rebuilt when checkpointer changes)."""
    global _compiled_graph
    if _compiled_graph is None:
        logger.info("Compiling NexTrip supervisor graph")
        _compiled_graph = build_graph(checkpointer=checkpointer)
    return _compiled_graph


def reset_graph() -> None:
    """Drop the cached compiled graph (used on app shutdown / tests)."""
    global _compiled_graph
    _compiled_graph = None


async def run_turn(
    *,
    user_text: str,
    thread_id: str,
    graph: Any | None = None,
) -> str:
    """Invoke one user turn and return the latest assistant text."""
    from langchain_core.messages import AIMessage, HumanMessage

    g = graph or get_graph()
    config = {"configurable": {"thread_id": thread_id}}
    result = await g.ainvoke(
        {"messages": [HumanMessage(content=user_text)]},
        config=config,
    )
    messages = result.get("messages") or []
    for message in reversed(messages):
        if isinstance(message, AIMessage) and message.content:
            content = message.content
            if isinstance(content, list):
                parts = [
                    block.get("text", "")
                    for block in content
                    if isinstance(block, dict)
                ]
                return "".join(parts) or str(content)
            return str(content)
    return "I couldn't produce a response."
