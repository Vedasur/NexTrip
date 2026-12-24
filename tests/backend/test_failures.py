"""Agent failures must return the node's fallback reply instead of crashing."""

from __future__ import annotations

from app.agents.schemas import AccessibilityInfo, DestinationBrief, FlightSearchResult
from conftest import run_turn, visited_nodes
from fakes import route, says, structured, tool_call


def _brief() -> DestinationBrief:
    return DestinationBrief(
        destination="Lisbon",
        best_time_to_visit="April to June",
        low_season="Winter",
        mean_budget_per_day="90 EUR",
        accessibility=AccessibilityInfo(
            visa="Schengen",
            need_car=False,
            public_transport="Good",
        ),
        recommended_duration_days="3",
    )


async def test_supervisor_error_returns_routing_fallback(graph, models):
    models["supervisor"].responses = [RuntimeError("supervisor down")]

    result = await run_turn(graph, "Hello", thread_id="sup-fail")

    assert "routing issue" in result["messages"][-1].content
    assert not models["responder"].calls


async def test_advisor_error_returns_to_supervisor(graph, models):
    models["supervisor"].responses = [
        route(next_agent="advisor", reasoning="Research Lisbon", destination="Lisbon"),
        route(next_agent="finish", reasoning="Tell the traveler research failed"),
    ]
    models["advisor"].responses = [RuntimeError("advisor down")]
    models["responder"].responses = [says("I could not research Lisbon right now.")]

    nodes = await visited_nodes(graph, "Lisbon", thread_id="adv-fail")
    state = (await graph.aget_state({"configurable": {"thread_id": "adv-fail"}})).values

    assert nodes == ["supervisor", "advisor", "supervisor", "responder"]
    assert any(
        "couldn't complete destination research" in str(message.content)
        for message in state["messages"]
    )
    assert state["messages"][-1].content == "I could not research Lisbon right now."


async def test_responder_error_returns_writing_fallback(graph, models):
    models["supervisor"].responses = [
        route(next_agent="finish", reasoning="Reply"),
    ]
    models["responder"].responses = [RuntimeError("responder down")]

    result = await run_turn(graph, "Hello", thread_id="resp-fail")

    assert "trouble writing a reply" in result["messages"][-1].content


async def test_invalid_structured_output_does_not_crash_the_turn(graph, models):
    models["supervisor"].responses = [
        route(next_agent="advisor", reasoning="Research Lisbon", destination="Lisbon"),
        route(next_agent="finish", reasoning="Explain that the brief was incomplete"),
    ]
    models["advisor"].responses = [says("this is not a destination brief")]
    models["responder"].responses = [says("I could not finish the destination brief.")]

    result = await run_turn(graph, "Lisbon", thread_id="bad-brief")

    assert result["messages"][-1].content == "I could not finish the destination brief."
    assert any(
        "couldn't complete destination research" in str(message.content)
        for message in result["messages"]
    )


async def test_serpapi_error_does_not_crash_the_turn(graph, models, apis):
    apis.serpapi_error = RuntimeError("SerpApi google_flights returned HTTP 500")
    models["supervisor"].responses = [
        route(
            next_agent="flight_scout",
            reasoning="Search the flight",
            origin="Lisbon",
            destination="Porto",
            origin_airport="LIS",
            destination_airport="OPO",
            depart_date="2026-05-01",
            trip_type="one-way",
            travel_class="economy",
        ),
        route(next_agent="finish", reasoning="Say the flight search failed"),
    ]
    models["flight_scout"].responses = [
        tool_call(
            "search_flights",
            origin="LIS",
            destination="OPO",
            outbound_date="2026-05-01",
            trip_type="one-way",
            travel_class="economy",
        ),
        structured(
            FlightSearchResult(
                origin="LIS",
                destination="OPO",
                note="The flight search failed.",
            )
        ),
    ]
    models["responder"].responses = [says("The flight search is unavailable.")]

    result = await run_turn(graph, "Flights", thread_id="serp-fail")
    state = (await graph.aget_state({"configurable": {"thread_id": "serp-fail"}})).values

    assert result["messages"][-1].content == "The flight search is unavailable."
    assert apis.serpapi_calls
    tool_text = str(models["flight_scout"].calls[1].tool_results[0].content)
    assert "error" in tool_text
    assert state["flight_search"]["note"] == "The flight search failed." or state["flight_search"]["options"] == []
