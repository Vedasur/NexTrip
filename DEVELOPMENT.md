# DEVELOPMENT

## [2026-12-13 16:18] - FEATURE

### Changes
- Real streaming for `/v1/chat/completions`: `astream_events` emits a live `<think>` progress block (agent starts + tool start/end summaries), then streams the final answer token by token.
- Added a dedicated **responder** node that writes the traveler-facing reply as plain text (tagged `nextrip_responder`) so tokens can stream. Supervisor `finish` now routes to `responder` instead of writing `user_reply`.
- Removed `user_reply` from `RouterDecision`; `reasoning` is either the specialist task brief or the responder reply brief.
- Shared `state_snapshot()` helper in `state.py` for supervisor and responder.
- Updated production prompts in `agent_prompts.md` (supervisor reply-brief guidance + new `nextrip-responder`).

### Files Modified
- `backend/app/agents/responder.py` (new), `supervisor.py`, `graph.py`, `state.py`, `schemas.py`, `prompts.py`
- `backend/app/api/v1/openai_compat.py`
- `agent_prompts.md`, `README.md`, `DEVELOPMENT.md`

### Rationale
Fake post-hoc chunking left Open WebUI blank for the whole multi-agent turn. Progress + token streaming makes long advisor/planner/flight runs feel alive.

### Breaking Changes
- Create Langfuse prompt `nextrip-responder` (label `production`); local fallback covers missing prompts until then.
- Update `nextrip-supervisor` in Langfuse to drop `user_reply` and write a reply brief on finish (see `agent_prompts.md`). Old supervisor prompts that still emit `user_reply` are harmless (extra field ignored by Pydantic) but will not write a good reply brief.

### Next Steps
- Paste the updated supervisor + new responder prompts into Langfuse.
- Optional: stream specialist LLM tokens into the think block for even richer progress.

## [2026-12-13 16:02] - BUGFIX

### Changes
- Every chat turn failed with "I hit a routing issue" because OpenAI returned 400: `gpt-6.1-terra` only supports the default temperature, and agents hard-coded 0.0-0.2.
- `get_chat_model()` no longer takes a temperature; it sends `temperature` only when the new optional `OPENAI_TEMPERATURE` setting is set (validated 0-2). Default is unset, so the model's default applies.
- Removed hard-coded temperatures from the supervisor, advisor, planner, and flight scout.

### Files Modified
- `backend/app/agents/llm.py`, `backend/app/core/config.py`
- `backend/app/agents/supervisor.py`, `advisor.py`, `planner.py`, `flight_scout.py`
- `.env.example`, `README.md`, `agent_prompts.md`, `DEVELOPMENT.md`

### Rationale
Reasoning-style models reject non-default temperatures. Making it opt-in keeps NexTrip compatible with them, while still allowing a low temperature on models that support it.

### Breaking Changes
Per-agent temperatures are gone. Set `OPENAI_TEMPERATURE` for a single global value if your model supports it.

## [2026-12-13 15:49] - DOCS

### Changes
- Added `agent_prompts.md` with detailed production system prompts for `nextrip-supervisor`, `nextrip-advisor`, `nextrip-planner`, and `nextrip-flight-scout`, ready to paste into Langfuse.
- Supervisor prompt: step-by-step routing procedure, loop guard (never re-call a specialist for the same request; no retry after failure), trip-fact extraction rules (IATA, YYYY-MM-DD, budget normalization, ISO currency), and the requirement that `reasoning` be a self-contained specialist task brief (it becomes `task_brief`). Also covers user-reply style and safety/scope rules.
- Specialist prompts: research/search method, field-by-field output guidance matching `schemas.py`, budget derivation (planner), IATA resolution and placeholder validation (flight scout), tool-call limits, and edge cases.
- README: replaced the duplicated short prompt bodies with a pointer table to `agent_prompts.md`; added the file to the project structure.

### Files Modified
- `agent_prompts.md` (new)
- `README.md`
- `DEVELOPMENT.md`

### Rationale
The original prompts were minimal. Production prompts need explicit procedures, output contracts, and failure handling. Keeping a single copy in `agent_prompts.md` avoids drift between the README and Langfuse.

### Breaking Changes
None. No code changes; local fallbacks in `backend/app/agents/prompts.py` are unchanged.

### Next Steps
- Pass the current date to the supervisor (e.g. a `{{current_date}}` variable) so relative dates like "next Friday" can be resolved.
- Optionally sync the local fallbacks in `prompts.py` with the new prompts.

## [2026-03-29] - FEATURE

### Changes
- Integrated Langfuse Cloud for prompt management and agent tracing.
- Moved the four system prompts into `agents/prompts.py` as local fallbacks; runtime loads `nextrip-supervisor`, `nextrip-advisor`, `nextrip-planner`, `nextrip-flight-scout` from Langfuse (`production` label) with 60s cache.
- Supervisor context (`trip_state`, `advisor_brief`, `stay_plan`, `flight_watch`) is now template variables instead of string concatenation.
- Wired `CallbackHandler` into `/v1/chat/completions` with `langfuse_session_id` / `langfuse_user_id` / tags; specialists forward `RunnableConfig` so nested spans share one trace.
- Open WebUI compose service now sets `ENABLE_FORWARD_USER_INFO_HEADERS=true`.
- Added `LANGFUSE_*` settings and documented the exact prompts to create in the Langfuse UI.

### Files Modified
- `pyproject.toml`, `uv.lock`, `.env.example`
- `backend/app/core/config.py`, `backend/app/core/observability.py`, `backend/app/main.py`
- `backend/app/agents/prompts.py`, `supervisor.py`, `advisor.py`, `planner.py`, `flight_scout.py`
- `backend/app/api/v1/openai_compat.py`
- `docker-compose.yml`, `README.md`, `DEVELOPMENT.md`

### Rationale
Edit prompts in Langfuse without redeploying, and inspect every supervisor/specialist/tool/LLM call grouped by Open WebUI chat session.

### Breaking Changes
None. Langfuse is off by default (`LANGFUSE_ENABLED=false`); local fallbacks keep behavior identical until enabled.

### Next Steps
- Create the four prompts in Langfuse Cloud and set `LANGFUSE_ENABLED=true`
- Optional Discord bot adapter on the same graph
- Analytics views / charts over `flight_price_snapshots`

## [2026-03-29] - FEATURE

### Changes
- Bootstrapped NexTrip as a uv-managed Python project with a `backend/app` package.
- Implemented LangGraph supervisor orchestrator with shared `TripState` and three specialists (Advisor / Vacation Planner / Flight Scout).
- Advisor uses Tavily advanced search with structured `DestinationBrief` covering seasonality, budget, accessibility, cities, duration, and downsides.
- Vacation Planner uses SerpApi `tripadvisor` + `tripadvisor_place` for hotels/restaurants, budget filter, rating sort.
- Flight Scout wraps `fast-flights`, upserts `tracked_flights`, and returns current options.
- Added Postgres models + Alembic migration for watchlist and idempotent daily `flight_price_snapshots`.
- Added APScheduler worker for daily price scouting.
- Exposed OpenAI-compatible `/v1/models` and `/v1/chat/completions` (SSE) for Open WebUI, plus flight history read APIs.
- Dockerized with uv-based Dockerfile and compose stack: postgres, backend, scheduler, open-webui.

### Files Modified
- `pyproject.toml`, `uv.lock`, `.env.example`, `.dockerignore`
- `backend/app/**` (core, agents, tools, api, db, services, worker, entrypoint)
- `backend/alembic/**`, `backend/alembic.ini`, `backend/Dockerfile`
- `docker-compose.yml`, `README.md`, `DEVELOPMENT.md`

### Rationale
Deliver a supervisor-pattern trip advisor that can research destinations, plan stays, scout flights, and accumulate price history for analytics, with Open WebUI as the chat front door.

### Breaking Changes
None (greenfield).

### Next Steps
- Optional Discord bot adapter on the same graph
- Analytics views / charts over `flight_price_snapshots`
- Auth on `/v1` and flight read endpoints beyond the Open WebUI bearer key
