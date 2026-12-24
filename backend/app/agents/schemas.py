"""Structured outputs for supervisor routing and specialist briefs."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class CityHighlight(BaseModel):
    name: str = Field(description="City or area name")
    advantages: str = Field(description="Why visit this city / area")


class AccessibilityInfo(BaseModel):
    visa: str = Field(description="Visa / entry requirements summary")
    need_car: bool = Field(description="Whether a rental car is typically needed")
    public_transport: str = Field(
        description="Quality and coverage of public transport"
    )
    infrastructure_notes: str = Field(
        default="",
        description="Other infrastructure notes (airports, roads, accessibility)",
    )


class DestinationBrief(BaseModel):
    destination: str
    best_time_to_visit: str
    low_season: str
    mean_budget_per_day: str = Field(
        description="Typical mid-range daily budget with currency"
    )
    accessibility: AccessibilityInfo
    cities: list[CityHighlight] = Field(default_factory=list)
    recommended_duration_days: str
    downsides: list[str] = Field(default_factory=list)
    sources_summary: str = Field(
        default="",
        description="Short note on what sources informed this brief",
    )


class PlacePick(BaseModel):
    name: str
    place_id: int | str | None = None
    rating: float | None = None
    price: float | None = None
    why: str = ""


class StayPlan(BaseModel):
    destination: str
    budget_note: str = ""
    hotels: list[PlacePick] = Field(default_factory=list)
    restaurants: list[PlacePick] = Field(default_factory=list)
    summary: str = ""


class FlightOption(BaseModel):
    airline: str
    price: float
    stops: int | None = None
    duration_minutes: int | None = None
    departure_time: str | None = None
    arrival_time: str | None = None
    flight_numbers: list[str] = Field(default_factory=list)


class PriceHistoryPoint(BaseModel):
    date: str
    price: float


class PriceInsights(BaseModel):
    lowest_price: float | None = None
    price_level: str | None = None
    typical_price_range: list[float] | None = None
    price_history: list[PriceHistoryPoint] = Field(default_factory=list)


class AirportOption(BaseModel):
    iata: str
    name: str
    city: str = ""
    country: str = ""


class AirportChoice(BaseModel):
    role: Literal["origin", "destination"]
    query: str = ""
    options: list[AirportOption] = Field(default_factory=list)
    all_airports_code: str = Field(
        default="",
        description="Comma-separated IATA codes to search all listed airports",
    )


class FlightSearchResult(BaseModel):
    origin: str = ""
    destination: str = ""
    outbound_date: str = ""
    return_date: str | None = None
    trip_type: str | None = None
    travel_class: str | None = None
    currency: str = "EUR"
    best_price: float | None = None
    options: list[FlightOption] = Field(default_factory=list)
    price_insights: PriceInsights | None = None
    airport_choices: list[AirportChoice] = Field(
        default_factory=list,
        description=(
            "When resolve_airport returns multiple/ambiguous airports, "
            "list choices here instead of searching so the traveler can pick."
        ),
    )
    missing_params: list[str] = Field(default_factory=list)
    note: str = ""


class FlightDeal(BaseModel):
    destination: str = ""
    country: str = ""
    price: float
    currency: str = "EUR"
    average_price: float | None = None
    discount_percentage: float | None = None
    outbound_date: str | None = None
    return_date: str | None = None
    departure_airport: str | None = None
    arrival_airport: str | None = None
    airline: str | None = None
    stops: int | None = None
    duration_minutes: int | None = None
    description: str | None = None
    highlights: str | None = None
    flight_link: str | None = None


class FlightDealsResult(BaseModel):
    departure: str = ""
    currency: str = "EUR"
    outbound_date: str | None = None
    return_date: str | None = None
    trip_type: str | None = None
    travel_class: str | None = None
    requested_count: int = 5
    found_count: int = 0
    best_price: float | None = None
    deals: list[FlightDeal] = Field(default_factory=list)
    airport_choices: list[AirportChoice] = Field(
        default_factory=list,
        description=(
            "When resolve_airport returns multiple/ambiguous airports, "
            "list choices here instead of searching so the traveler can pick."
        ),
    )
    missing_params: list[str] = Field(default_factory=list)
    note: str = ""


class ChartArtifact(BaseModel):
    chart_type: str = Field(description="MCP tool / chart kind used")
    title: str
    image_url: str
    caption: str = ""


class ChartGallery(BaseModel):
    charts: list[ChartArtifact] = Field(default_factory=list)
    note: str = ""


class RouterDecision(BaseModel):
    """Supervisor routing decision."""

    next_agent: Literal[
        "advisor",
        "planner",
        "flight_scout",
        "deal_finder",
        "chart_analyst",
        "finish",
    ]
    reasoning: str = Field(
        description=(
            "Task brief for the specialist when routing to advisor/planner/"
            "flight_scout/deal_finder/chart_analyst; reply brief for the "
            "responder when finishing."
        )
    )
    origin: str | None = None
    destination: str | None = None
    origin_airport: str | None = Field(
        default=None,
        description="Resolved IATA code(s) for origin, e.g. CDG or CDG,ORY",
    )
    destination_airport: str | None = Field(
        default=None,
        description="Resolved IATA code(s) for destination, e.g. LIS or JFK,LGA",
    )
    depart_date: str | None = None
    return_date: str | None = None
    trip_type: Literal["one-way", "round-trip"] | None = None
    travel_class: (
        Literal["economy", "premium-economy", "business", "first"] | None
    ) = None
    stops: Literal["any", "nonstop", "1-or-fewer", "2-or-fewer"] | None = None
    max_results: int | None = None
    deals_count: int | None = Field(
        default=None,
        description="How many flight deals to return when the traveler asks",
    )
    travelers: int | None = None
    budget_total: float | None = None
    currency: str | None = None
