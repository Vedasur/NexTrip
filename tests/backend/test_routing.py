"""Supervisor routing and shared trip state across the graph."""

from __future__ import annotations

from app.agents.schemas import AccessibilityInfo, DestinationBrief, StayPlan
from conftest import run_turn, visited_nodes
from fakes import route, says, structured, tool_call


def _brief() -> DestinationBrief:
    return DestinationBrief(
        destination="Lisbon",
        best_time_to_visit="April to June",
        low_season="November to February",
        mean_budget_per_day="90 EUR",
        accessibility=AccessibilityInfo(
            visa="Schengen rules apply",
            need_car=False,
            public_transport="Metro and trams",
        ),
        recommended_duration_days="4",
    )


async def test_advisor_turn_routes_through_specialist_then_responder(graph, models):
    models["supervisor"].responses = [
        route(next_agent="advisor", reasoning="Research Lisbon", destination="Lisbon"),
        route(next_agent="finish", reasoning="Present the Lisbon brief"),
    ]
    models["advisor"].responses = [
        tool_call("destination_web_research", query="best time to visit Lisbon"),
        structured(_brief()),
    ]
    models["responder"].responses = [says("Lisbon is lovely in spring.")]

    nodes = await visited_nodes(graph, "Tell me about Lisbon")
    state = (await graph.aget_state({"configurable": {"thread_id": "thread-1"}})).values

    assert nodes == ["supervisor", "advisor", "supervisor", "responder"]
    assert state["destination"] == "Lisbon"
    assert state["advisor_brief"]["destination"] == "Lisbon"
    assert state["messages"][-1].content == "Lisbon is lovely in spring."
    assert models["advisor"].calls[0].system_text.startswith("You are the NexTrip Destination Advisor")


async def test_direct_finish_skips_specialists(graph, models):
    models["supervisor"].responses = [
        route(next_agent="finish", reasoning="Greet the traveler"),
    ]
    models["responder"].responses = [says("Hello! Where would you like to go?")]

    nodes = await visited_nodes(graph, "Hello", thread_id="greet")

    assert nodes == ["supervisor", "responder"]
    assert not models["advisor"].calls
    assert not models["planner"].calls
    assert not models["flight_scout"].calls


async def test_supervisor_copies_trip_facts_into_state(graph, models):
    models["supervisor"].responses = [
        route(
            next_agent="finish",
            reasoning="Confirm the trip facts",
            origin="Lisbon",
            destination="Porto",
            origin_airport="LIS",
            destination_airport="OPO",
            depart_date="2026-05-01",
            return_date="2026-05-04",
            trip_type="round-trip",
            travel_class="economy",
            travelers=2,
            budget_total=800,
            currency="EUR",
        ),
    ]
    models["responder"].responses = [says("I have your Porto trip details.")]

    await run_turn(graph, "Two of us, Lisbon to Porto", thread_id="facts")
    state = (await graph.aget_state({"configurable": {"thread_id": "facts"}})).values

    assert state["origin"] == "Lisbon"
    assert state["destination"] == "Porto"
    assert state["origin_airport"] == "LIS"
    assert state["destination_airport"] == "OPO"
    assert state["depart_date"] == "2026-05-01"
    assert state["return_date"] == "2026-05-04"
    assert state["trip_type"] == "round-trip"
    assert state["travel_class"] == "economy"
    assert state["travelers"] == 2
    assert state["budget_total"] == 800
    assert state["currency"] == "EUR"
    assert state["next_agent"] == "finish"


async def test_one_turn_can_visit_two_specialists(graph, models, apis):
    models["supervisor"].responses = [
        route(next_agent="advisor", reasoning="Research Lisbon", destination="Lisbon"),
        route(next_agent="planner", reasoning="Find Lisbon hotels", destination="Lisbon"),
        route(next_agent="finish", reasoning="Present the brief and hotels"),
    ]
    models["advisor"].responses = [
        tool_call("destination_web_research", query="Lisbon"),
        structured(_brief()),
    ]
    models["planner"].responses = [
        tool_call("search_hotels", query="Lisbon hotels", budget_per_night=120, limit=8, top_n=5),
        structured(StayPlan(destination="Lisbon", summary="Hotels found")),
    ]
    models["responder"].responses = [says("Here is Lisbon, plus hotel ideas.")]

    nodes = await visited_nodes(graph, "Plan Lisbon", thread_id="multi")

    assert nodes == [
        "supervisor",
        "advisor",
        "supervisor",
        "planner",
        "supervisor",
        "responder",
    ]
    assert apis.tavily_calls
    assert any(call.get("engine") == "tripadvisor" for call in apis.serpapi_calls)


async def test_second_turn_keeps_state_on_the_same_thread(graph, models):
    models["supervisor"].responses = [
        route(next_agent="advisor", reasoning="Research Lisbon", destination="Lisbon"),
        route(next_agent="finish", reasoning="Present the brief"),
        route(next_agent="finish", reasoning="Answer from the saved brief"),
    ]
    models["advisor"].responses = [
        tool_call("destination_web_research", query="Lisbon"),
        structured(_brief()),
    ]
    models["responder"].responses = [
        says("Lisbon brief ready."),
        says("You already have the Lisbon brief."),
    ]

    await run_turn(graph, "Tell me about Lisbon", thread_id="memory")
    second = await visited_nodes(graph, "Remind me", thread_id="memory")
    state = (await graph.aget_state({"configurable": {"thread_id": "memory"}})).values

    assert second == ["supervisor", "responder"]
    assert state["advisor_brief"]["best_time_to_visit"] == "April to June"
    assert len(models["advisor"].calls) == 2
    # The follow-up supervisor call sees the brief saved by the first turn.
    follow_up = " ".join(str(message.content) for message in models["supervisor"].calls[-1].messages)
    assert "has_advisor_brief=True" in follow_up
    assert "April to June" in follow_up
