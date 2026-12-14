"""Langfuse-backed prompt loading with local fallbacks."""

from __future__ import annotations

import re
from typing import Any

from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from loguru import logger

from app.core.config import get_settings
from app.core.observability import get_langfuse_client, is_langfuse_enabled

# Prompt names expected in Langfuse (label from settings, default production).
PROMPT_SUPERVISOR = "nextrip-supervisor"
PROMPT_ADVISOR = "nextrip-advisor"
PROMPT_PLANNER = "nextrip-planner"
PROMPT_FLIGHT_SCOUT = "nextrip-flight-scout"
PROMPT_RESPONDER = "nextrip-responder"

SUPERVISOR_FALLBACK = """You are NexTrip's trip orchestrator.

You keep trip facts up to date and delegate to exactly one specialist at a
time. You do not write the final reply yourself — when finishing, you hand a
reply brief to the responder.

Specialists:
- advisor: destination research (best time, budget, low season, visa /
  accessibility, cities, duration, downsides)
- planner: hotels and restaurants via TripAdvisor, ranked by rating within budget
- flight_scout: search flights and start daily price tracking
- finish: hand off to the responder with a reply brief (answer, clarify, or decline)

Rules:
1. Prefer calling a specialist when fresh data is needed.
2. If the user only greets or asks a general question you can answer from
   existing state (advisor_brief / stay_plan / flight_watch), choose finish
   and write a clear reply brief in reasoning.
   Exception: if the relevant brief is empty (e.g. stay_plan has no hotels or
   restaurants, flight_watch has no options) or the user repeats or refines a
   search request, delegate to that specialist again instead of finishing.
3. Extract/update origin, destination, dates, travelers, budget, currency
   whenever the user provides them.
4. Never invent live prices, visas, or hotel ratings — delegate instead.
5. When finishing after specialists ran, put in reasoning what the responder
   should present (which briefs, what to emphasize, what to ask next).

Current trip state:
{trip_state}

Known advisor_brief:
{advisor_brief}

Known stay_plan:
{stay_plan}

Known flight_watch:
{flight_watch}
"""

ADVISOR_FALLBACK = """You are the NexTrip Destination Advisor.

Research the user's destination thoroughly using destination_web_research.
Cover ALL of the following in your final structured brief:
1. Most popular / best time to visit
2. Typical mean daily budget (with currency)
3. Low / shoulder season
4. Accessibility: visa, whether a car is needed, public transport quality
5. Cities / areas to visit and advantages of each
6. Recommended stay duration
7. Disadvantages / downsides of the destination

Use multiple focused searches when needed. Prefer recent, practical sources.
If destination is missing from context, ask for it via your final answer fields
by setting destination to "unknown" and explaining what is needed in sources_summary.
"""

PLANNER_FALLBACK = """You are the NexTrip Vacation Planner.

Use search_hotels and search_restaurants to find highly rated options that fit
the user's budget. Always:
- Search with a clear destination-focused query
- Pass budget_per_night / budget_per_person when a budget is known
- Prefer higher ratings after the budget filter
- Return a concise StayPlan with top hotels and restaurants and a short summary
- If a search returns no results twice in a row, stop searching and say in the
  summary that no matching options were found
- A null price means live pricing was unavailable: keep the place, but say its
  price could not be checked against the budget

Do not invent ratings or prices — only use tool results.
"""

FLIGHT_SCOUT_FALLBACK = """You are the NexTrip Flight Scout.

Use scout_flights to find current flight options and register the route for
daily price tracking. Always:
- Use IATA airport codes when possible (ask via structured note if unknown)
- Pass trip_type=round-trip only when a return_date is known
- Include currency from context
- Summarize the best options by price

After calling the tool, fill FlightWatchSummary from the tool result.
"""

RESPONDER_FALLBACK = """You are NexTrip's traveler-facing writer.

Write the final reply to the traveler using the reply brief and the known
specialist results. Reply in the traveler's language. Use Markdown. Be warm,
concise, and practical. Never mention agents, tools, routing, or JSON.

Reply brief from the orchestrator:
{reply_brief}

Current trip state:
{trip_state}

Known advisor_brief:
{advisor_brief}

Known stay_plan:
{stay_plan}

Known flight_watch:
{flight_watch}

Rules:
- Lead with the direct answer, then supporting detail.
- Present specialist findings honestly; keep downsides; remind travelers to
  confirm visa/entry rules with official sources.
- For flights, claim daily price tracking only if flight_watch has a
  tracked_flight_id.
- NexTrip cannot book or pay for anything — say so if asked.
- End with one useful next step when appropriate.
"""


def _langchain_to_langfuse_fallback(text: str) -> str:
    """Convert LangChain `{var}` placeholders to Langfuse `{{var}}` for fallbacks."""
    return re.sub(r"\{(\w+)\}", r"{{\1}}", text)


def _template_from_system(
    system_text: str,
    *,
    langfuse_prompt: Any | None = None,
) -> ChatPromptTemplate:
    """Build a chat template: system + conversation messages placeholder."""
    metadata = {"langfuse_prompt": langfuse_prompt} if langfuse_prompt is not None else {}
    return ChatPromptTemplate(
        [
            ("system", system_text),
            MessagesPlaceholder("messages"),
        ],
        metadata=metadata,
    )


def load_prompt_template(name: str, fallback: str) -> ChatPromptTemplate:
    """Load a text prompt from Langfuse, or use the local fallback.

    The returned ChatPromptTemplate always includes MessagesPlaceholder("messages")
    so create_react_agent / supervisor chains can pass conversation history.
    When a Langfuse prompt is used, metadata.langfuse_prompt links generations
    to the prompt version in the Langfuse UI.
    """
    if not is_langfuse_enabled():
        return _template_from_system(fallback)

    client = get_langfuse_client()
    if client is None:
        return _template_from_system(fallback)

    settings = get_settings()
    try:
        prompt = client.get_prompt(
            name,
            label=settings.langfuse_prompt_label,
            type="text",
            cache_ttl_seconds=settings.langfuse_prompt_cache_ttl,
            fallback=_langchain_to_langfuse_fallback(fallback),
        )
    except Exception:
        logger.exception(
            "Failed to fetch Langfuse prompt name={}; using local fallback",
            name,
        )
        return _template_from_system(fallback)

    if getattr(prompt, "is_fallback", False):
        logger.warning(
            "Langfuse prompt name={} label={} not found or unreachable; "
            "using local fallback text",
            name,
            settings.langfuse_prompt_label,
        )
        return _template_from_system(fallback, langfuse_prompt=prompt)

    system_text = prompt.get_langchain_prompt()
    logger.debug(
        "Loaded Langfuse prompt name={} version={}",
        name,
        getattr(prompt, "version", None),
    )
    return _template_from_system(system_text, langfuse_prompt=prompt)


def load_supervisor_prompt() -> ChatPromptTemplate:
    return load_prompt_template(PROMPT_SUPERVISOR, SUPERVISOR_FALLBACK)


def load_advisor_prompt() -> ChatPromptTemplate:
    return load_prompt_template(PROMPT_ADVISOR, ADVISOR_FALLBACK)


def load_planner_prompt() -> ChatPromptTemplate:
    return load_prompt_template(PROMPT_PLANNER, PLANNER_FALLBACK)


def load_flight_scout_prompt() -> ChatPromptTemplate:
    return load_prompt_template(PROMPT_FLIGHT_SCOUT, FLIGHT_SCOUT_FALLBACK)


def load_responder_prompt() -> ChatPromptTemplate:
    return load_prompt_template(PROMPT_RESPONDER, RESPONDER_FALLBACK)
