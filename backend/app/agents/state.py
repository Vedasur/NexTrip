"""Shared LangGraph trip state."""

from __future__ import annotations

from typing import Annotated, Any, Literal, NotRequired, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class TripState(TypedDict):
    """Conversation + trip facts shared by supervisor and specialists."""

    messages: Annotated[list[AnyMessage], add_messages]
    origin: NotRequired[str | None]
    destination: NotRequired[str | None]
    origin_airport: NotRequired[str | None]
    destination_airport: NotRequired[str | None]
    depart_date: NotRequired[str | None]
    return_date: NotRequired[str | None]
    trip_type: NotRequired[str | None]
    travel_class: NotRequired[str | None]
    stops: NotRequired[str | None]
    max_results: NotRequired[int | None]
    travelers: NotRequired[int]
    budget_total: NotRequired[float | None]
    currency: NotRequired[str]
    advisor_brief: NotRequired[dict[str, Any] | None]
    stay_plan: NotRequired[dict[str, Any] | None]
    flight_search: NotRequired[dict[str, Any] | None]
    charts: NotRequired[list[dict[str, Any]] | None]
    next_agent: NotRequired[
        Literal["advisor", "planner", "flight_scout", "chart_analyst", "finish"]
        | None
    ]
    task_brief: NotRequired[str | None]


def state_snapshot(state: TripState) -> str:
    """Compact trip-fact summary for supervisor / responder prompts."""
    return (
        f"origin={state.get('origin')}, destination={state.get('destination')}, "
        f"origin_airport={state.get('origin_airport')}, "
        f"destination_airport={state.get('destination_airport')}, "
        f"depart_date={state.get('depart_date')}, return_date={state.get('return_date')}, "
        f"trip_type={state.get('trip_type')}, travel_class={state.get('travel_class')}, "
        f"stops={state.get('stops')}, max_results={state.get('max_results')}, "
        f"travelers={state.get('travelers')}, budget_total={state.get('budget_total')}, "
        f"currency={state.get('currency') or 'USD'}, "
        f"has_advisor_brief={bool(state.get('advisor_brief'))}, "
        f"has_stay_plan={bool(state.get('stay_plan'))}, "
        f"has_flight_search={bool(state.get('flight_search'))}, "
        f"has_charts={bool(state.get('charts'))}"
    )
