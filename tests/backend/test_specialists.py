"""Specialist tool loops and structured results written into trip state."""

from __future__ import annotations

import json

from app.agents.prompts import (
    ADVISOR_FALLBACK,
    FLIGHT_SCOUT_FALLBACK,
    PLANNER_FALLBACK,
)
from app.agents.schemas import (
    AccessibilityInfo,
    DestinationBrief,
    FlightOption,
    FlightSearchResult,
    PlacePick,
    StayPlan,
)
from conftest import run_turn
from fakes import route, says, structured, tool_call


def _brief(**overrides) -> DestinationBrief:
    data = {
        "destination": "Lisbon",
        "best_time_to_visit": "April to June",
        "low_season": "November to February",
        "mean_budget_per_day": "90 EUR",
        "accessibility": AccessibilityInfo(
            visa="Schengen rules apply",
            need_car=False,
            public_transport="Metro and trams",
        ),
        "recommended_duration_days": "4",
        "sources_summary": "Stubbed web results",
    }
    data.update(overrides)
    return DestinationBrief(**data)


async def test_advisor_searches_then_writes_the_brief(graph, models, apis):
    models["supervisor"].responses = [
        route(next_agent="advisor", reasoning="Research Lisbon", destination="Lisbon"),
        route(next_agent="finish", reasoning="Present the brief"),
    ]
    models["advisor"].responses = [
        tool_call("destination_web_research", query="Lisbon weather and budget"),
        structured(_brief()),
    ]
    models["responder"].responses = [says("Lisbon brief.")]

    await run_turn(graph, "Advise me on Lisbon", thread_id="advisor")
    state = (await graph.aget_state({"configurable": {"thread_id": "advisor"}})).values

    assert apis.tavily_calls[0]["query"] == "Lisbon weather and budget"
    assert state["advisor_brief"]["mean_budget_per_day"] == "90 EUR"
    assert state["advisor_brief"]["accessibility"]["need_car"] is False
    tool_results = models["advisor"].calls[1].tool_results
    assert tool_results and "Lisbon travel guide" in str(tool_results[0].content)


async def test_planner_filters_budget_and_ranks_by_rating(graph, models, apis):
    models["supervisor"].responses = [
        route(
            next_agent="planner",
            reasoning="Find Lisbon hotels under 120",
            destination="Lisbon",
            currency="EUR",
        ),
        route(next_agent="finish", reasoning="Present the hotels"),
    ]
    models["planner"].responses = [
        tool_call(
            "search_hotels",
            query="Lisbon hotels",
            budget_per_night=120,
            limit=8,
            top_n=5,
        ),
        tool_call("search_restaurants", query="Lisbon restaurants", limit=8, top_n=5),
        structured(
            StayPlan(
                destination="Lisbon",
                hotels=[PlacePick(name="placeholder")],
                summary="Stay plan ready",
            )
        ),
    ]
    models["responder"].responses = [says("Hotels and restaurants.")]

    await run_turn(graph, "Hotels in Lisbon", thread_id="planner")

    hotel_results = json.loads(models["planner"].calls[1].tool_results[0].content)
    names = [hotel["name"] for hotel in hotel_results]
    assert names == ["Memmo Alfama", "Hotel da Baixa"]
    assert all(hotel["price"] <= 120 for hotel in hotel_results)
    assert "Over Budget Palace" not in names
    restaurant_results = json.loads(models["planner"].calls[2].tool_results[-1].content)
    assert [item["name"] for item in restaurant_results] == [
        "Cervejaria Ramiro",
        "O Velho Eurico",
    ]
    state = (await graph.aget_state({"configurable": {"thread_id": "planner"}})).values
    assert state["stay_plan"]["destination"] == "Lisbon"
    assert models["planner"].calls[0].system_text.startswith(PLANNER_FALLBACK.splitlines()[0])


async def test_flight_scout_resolves_airports_and_keeps_tool_prices(graph, models, apis):
    models["supervisor"].responses = [
        route(
            next_agent="flight_scout",
            reasoning="Search Lisbon to Porto",
            origin="Lisbon",
            destination="Porto",
            depart_date="2026-05-01",
            trip_type="one-way",
            travel_class="economy",
            currency="EUR",
        ),
        route(next_agent="finish", reasoning="Present the flights"),
    ]
    models["flight_scout"].responses = [
        tool_call("resolve_airport", query="Lisbon"),
        tool_call("resolve_airport", query="Porto"),
        tool_call(
            "search_flights",
            origin="LIS",
            destination="OPO",
            outbound_date="2026-05-01",
            trip_type="one-way",
            travel_class="economy",
            currency="EUR",
        ),
        # The model under-reports the fare; the node must keep the tool price.
        structured(
            FlightSearchResult(
                origin="LIS",
                destination="OPO",
                outbound_date="2026-05-01",
                trip_type="one-way",
                travel_class="economy",
                currency="EUR",
                best_price=1,
                options=[FlightOption(airline="Invented Air", price=1)],
            )
        ),
    ]
    models["responder"].responses = [says("Flights found.")]

    await run_turn(graph, "Flights Lisbon to Porto", thread_id="flights")
    state = (await graph.aget_state({"configurable": {"thread_id": "flights"}})).values
    search = state["flight_search"]

    assert search["origin"] == "LIS"
    assert search["destination"] == "OPO"
    assert search["best_price"] == 45
    assert [option["price"] for option in search["options"]] == [45, 72]
    assert search["options"][0]["airline"] == "TAP Air Portugal"
    assert len(search["price_insights"]["price_history"]) == 2
    assert state["origin_airport"] == "LIS"
    assert state["destination_airport"] == "OPO"
    engines = [call.get("engine") for call in apis.serpapi_calls]
    assert engines == ["google_flights"]
    assert models["flight_scout"].calls[0].system_text.startswith(
        FLIGHT_SCOUT_FALLBACK.splitlines()[0]
    )


async def test_flight_scout_missing_parameters_does_not_call_serpapi(graph, models, apis):
    models["supervisor"].responses = [
        route(
            next_agent="flight_scout",
            reasoning="Search flights with the known facts",
            origin="Lisbon",
            destination="Porto",
        ),
        route(next_agent="finish", reasoning="Ask for the missing flight details"),
    ]
    models["flight_scout"].responses = [
        tool_call("search_flights", origin="LIS", destination="OPO"),
        structured(
            FlightSearchResult(
                origin="LIS",
                destination="OPO",
                missing_params=["outbound_date", "trip_type", "travel_class"],
                note="Please provide the outbound date, trip type, and travel class.",
            )
        ),
    ]
    models["responder"].responses = [says("Which date should I search?")]

    await run_turn(graph, "Flights to Porto", thread_id="missing")
    state = (await graph.aget_state({"configurable": {"thread_id": "missing"}})).values

    assert apis.serpapi_calls == []
    assert "outbound_date" in state["flight_search"]["missing_params"]
    tool_payload = json.loads(models["flight_scout"].calls[1].tool_results[0].content)
    assert tool_payload["status"] == "missing_parameters"


async def test_flight_scout_lists_multiple_airports_without_searching(graph, models, apis):
    models["supervisor"].responses = [
        route(
            next_agent="flight_scout",
            reasoning="Resolve Paris before searching",
            origin="Lisbon",
            destination="Paris",
            depart_date="2026-05-01",
            trip_type="one-way",
            travel_class="economy",
        ),
        route(next_agent="finish", reasoning="Ask which Paris airport"),
    ]
    models["flight_scout"].responses = [
        tool_call("resolve_airport", query="Paris", country="France"),
        structured(
            FlightSearchResult(
                destination="Paris",
                missing_params=["destination_airport"],
                note="Paris has several airports. Which one should I search?",
                airport_choices=[
                    {
                        "role": "destination",
                        "query": "Paris",
                        "all_airports_code": "CDG,ORY",
                        "options": [
                            {"iata": "CDG", "name": "Charles de Gaulle", "city": "Paris", "country": "France"},
                            {"iata": "ORY", "name": "Orly", "city": "Paris", "country": "France"},
                        ],
                    }
                ],
            )
        ),
    ]
    models["responder"].responses = [says("Paris has CDG and Orly.")]

    await run_turn(graph, "Fly to Paris", thread_id="paris")
    state = (await graph.aget_state({"configurable": {"thread_id": "paris"}})).values

    resolved = json.loads(models["flight_scout"].calls[1].tool_results[0].content)
    assert resolved["status"] == "multiple_airports"
    assert {airport["iata"] for airport in resolved["airports"]} >= {"CDG", "ORY"}
    assert apis.serpapi_calls == []
    assert state["flight_search"]["airport_choices"][0]["all_airports_code"] == "CDG,ORY"
    # Airport picker state must not be stored as a resolved destination code.
    assert state.get("destination_airport") in (None, "")


async def test_specialists_receive_their_system_prompts(graph, models):
    models["supervisor"].responses = [
        route(next_agent="advisor", reasoning="Research Lisbon", destination="Lisbon"),
        route(next_agent="finish", reasoning="Present the brief"),
    ]
    models["advisor"].responses = [structured(_brief())]
    models["responder"].responses = [says("Done.")]

    await run_turn(graph, "Lisbon", thread_id="prompts")

    assert ADVISOR_FALLBACK.splitlines()[0] in models["advisor"].calls[0].system_text
    assert "You are NexTrip's trip orchestrator." in models["supervisor"].calls[0].system_text
    assert "You are NexTrip's traveler-facing writer." in models["responder"].calls[0].system_text
