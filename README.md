# NexTrip

LangGraph trip planner and advisor. A supervisor orchestrator talks to the user, keeps a shared trip state, and delegates to three specialists:

1. **Advisor** — destination research via [Tavily](https://tavily.com/) (best time, budget, low season, visa/accessibility, cities, duration, downsides)
2. **Vacation Planner** — hotels & restaurants via [SerpApi TripAdvisor](https://serpapi.com/tripadvisor-search-api) (budget filter, rating rank)
3. **Flight Scout** — live options via [`fast-flights`](https://flights.aweird.me/) (Google Flights scraper), plus a Postgres watchlist and daily price snapshots for analytics

Chat UI is **[Open WebUI](https://github.com/open-webui/open-webui)** connected to an OpenAI-compatible `/v1` API on the FastAPI backend.

## Tech stack

| Layer | Choice |
| --- | --- |
| Agents | LangGraph supervisor + `create_react_agent` specialists |
| LLM | OpenAI-compatible chat model (`OPENAI_MODEL`, default `gpt-6.1-terra`) |
| API | FastAPI + Uvicorn |
| Config | pydantic-settings |
| Logging | Loguru (+ InterceptHandler for stdlib/uvicorn) |
| DB | PostgreSQL, SQLAlchemy async, Alembic |
| Flight scrape | `fast-flights` (optional Bright Data / SearchApi integration) |
| Research | Tavily Search |
| Hotels/restaurants | SerpApi `tripadvisor` + `tripadvisor_place` |
| Cron | APScheduler (daily price scout) |
| Observability | Langfuse Cloud (prompt management + tracing) |
| Packaging | uv + Docker Compose |
| Chat UI | Open WebUI |

## Project structure

```
backend/
  app/
    main.py                 # FastAPI app + lifespan / checkpointer
    entrypoint.py           # migrate + api|scheduler entry
    core/                   # settings, logging, Langfuse observability
    agents/                 # supervisor graph + specialists + prompts.py
    tools/                  # Tavily, TripAdvisor, fast-flights
    api/v1/                 # OpenAI-compat + flight history APIs
    db/                     # models, async engine
    services/               # daily price tracker
    worker/                 # APScheduler process
  alembic/                  # migrations
  Dockerfile
docker-compose.yml          # postgres, backend, scheduler, open-webui
agent_prompts.md            # production system prompts to paste into Langfuse
pyproject.toml
uv.lock
.env.example
```

There is no Streamlit `/frontend` — Open WebUI is the frontend (compose service on port 3000).

## Setup (uv)

```bash
# Install uv if needed: https://docs.astral.sh/uv/
cp .env.example .env
# fill OPENAI_API_KEY, TAVILY_API_KEY, SERPAPI_API_KEY, …

uv sync
```

Local API (Postgres must be reachable via `DATABASE_URL` / `DATABASE_URL_SYNC`):

```bash
uv run alembic -c backend/alembic.ini upgrade head
uv run nextrip-api
# or: uv run python -m app.entrypoint api
```

Scheduler only:

```bash
uv run nextrip-scheduler
```

## Environment variables

See [`.env.example`](.env.example). Important keys:

| Variable | Purpose |
| --- | --- |
| `OPENAI_API_KEY` | LLM provider key |
| `OPENAI_MODEL` | Chat model id (default `gpt-6.1-terra`) |
| `OPENAI_BASE_URL` | Optional custom OpenAI-compatible base URL |
| `OPENAI_TEMPERATURE` | Optional temperature (0-2) for all agents; unset = model default (required for models like `gpt-6.1-terra` that reject custom temperatures) |
| `TAVILY_API_KEY` | Advisor web research |
| `SERPAPI_API_KEY` | TripAdvisor hotel/restaurant search |
| `DATABASE_URL` | Async SQLAlchemy DSN (`postgresql+asyncpg://…`) |
| `DATABASE_URL_SYNC` | Sync DSN for Alembic + LangGraph checkpointer |
| `BACKEND_API_KEY` | Key Open WebUI sends to `/v1` |
| `FLIGHT_SCOUT_CRON_HOUR` | Daily scout hour (UTC, default `6`) |
| `FLIGHT_SCRAPER_INTEGRATION` | `none` \| `brightdata` \| `searchapi` |
| `BRIGHTDATA_ZONE` / `SEARCHAPI_API_KEY` | Optional scraper integrations |
| `LANGFUSE_ENABLED` | `true` to load remote prompts and emit traces |
| `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` | Langfuse Cloud project keys |
| `LANGFUSE_HOST` | Default `https://cloud.langfuse.com` |
| `LANGFUSE_PROMPT_LABEL` | Prompt label to fetch (default `production`) |
| `LANGFUSE_PROMPT_CACHE_TTL` | Prompt cache TTL seconds (default `60`) |

## Running with Docker Compose

```bash
cp .env.example .env   # fill secrets
docker compose up --build
```

Services:

| Service | URL / role |
| --- | --- |
| `backend` | http://localhost:8000 — agent API + OpenAI-compat `/v1` |
| `open-webui` | http://localhost:3000 — chat UI |
| `scheduler` | daily flight price scout |
| `postgres` | localhost:5432 |

Open WebUI is pre-wired with:

- `OPENAI_API_BASE_URLS=http://backend:8000/v1`
- `OPENAI_API_KEYS` from `BACKEND_API_KEY`
- `ENABLE_FORWARD_USER_INFO_HEADERS=true` (forwards `X-OpenWebUI-User-Id` for Langfuse user attribution)
- Ollama disabled

Select the **`nextrip`** model in Open WebUI and chat. If the model list is empty after first boot (PersistentConfig), add the connection under **Admin → Settings → Connections** with base URL `http://backend:8000/v1`.

## Langfuse (prompts + tracing)

NexTrip loads the four agent system prompts from [Langfuse Cloud](https://cloud.langfuse.com) and traces every graph turn (supervisor, specialists, tools, LLM calls) into one Langfuse **session** per Open WebUI chat (`langfuse_session_id` = thread id).

### Enable

1. Create a project in Langfuse Cloud and copy the public/secret keys.
2. In `.env` set:
   ```bash
   LANGFUSE_ENABLED=true
   LANGFUSE_PUBLIC_KEY=pk-lf-...
   LANGFUSE_SECRET_KEY=sk-lf-...
   LANGFUSE_HOST=https://cloud.langfuse.com
   ```
3. Create the five **text** prompts below with label **`production`**.
4. Restart the backend. Traces appear under Langfuse → Tracing; prompt versions link to generations via `langfuse_prompt` metadata.

If Langfuse is disabled, unreachable, or a prompt is missing, NexTrip falls back to the local prompt text in `backend/app/agents/prompts.py` and keeps serving requests.

### Prompts to create in the Langfuse UI

The full production prompts live in **[agent_prompts.md](agent_prompts.md)**, ready to copy and paste. Create five **Text** prompts with label **production**:

| Langfuse name | Variables |
| --- | --- |
| `nextrip-supervisor` | `{{trip_state}}`, `{{advisor_brief}}`, `{{stay_plan}}`, `{{flight_watch}}` |
| `nextrip-advisor` | none |
| `nextrip-planner` | none |
| `nextrip-flight-scout` | none |
| `nextrip-responder` | `{{reply_brief}}`, `{{trip_state}}`, `{{advisor_brief}}`, `{{stay_plan}}`, `{{flight_watch}}` |

In Langfuse, variables use double braces (`{{var}}`). Do not use single `{...}` anywhere else (LangChain would treat it as a variable). The shorter prompts in `backend/app/agents/prompts.py` are only offline fallbacks.

### What a trace looks like

Each `POST /v1/chat/completions` creates a run named `nextrip-turn` with tags `nextrip`, `open-webui`. Nested spans cover the supervisor routing call and any specialist ReAct loops (LLM + tools). Sessions group by chat thread; user id comes from `X-OpenWebUI-User-Id` when Open WebUI forwards user info headers.

## API endpoints

### OpenAI-compatible (Open WebUI)

- `GET /v1/models` — advertises model id `nextrip`
- `POST /v1/chat/completions` — runs the supervisor graph (supports `stream: true`)

When `stream: true`, the backend streams OpenAI-style SSE via LangGraph `astream_events`:
1. A collapsible `<think>…</think>` block with live progress (which agent is running, tool queries, short result summaries). Open WebUI renders this as a reasoning section.
2. The final answer token-by-token from the **responder** node (plain text, not structured JSON).

Thread / memory: prefers `x-chat-id` header, then body `chat_id`, then a hash of the first user message. State is checkpointed in Postgres when available.

### Health & flights

- `GET /health`
- `GET /api/v1/flights/tracked?active_only=true` — watchlist
- `GET /api/v1/flights/{id}/history` — daily price snapshots

Interactive docs: http://localhost:8000/docs

## Agent behavior

```text
User → Supervisor (classify + update trip facts)
         ├─ Advisor      → Tavily → DestinationBrief → Supervisor
         ├─ Planner      → SerpApi → StayPlan → Supervisor
         └─ Flight Scout → fast-flights + upsert watchlist → Supervisor
Supervisor → finish → Responder (plain-text reply, streamed) → user
```

Shared `TripState` carries origin/destination/dates/budget plus the latest specialist briefs so the orchestrator does not re-ask known facts. The supervisor writes a reply brief in `reasoning`; the responder turns it into the final message.

Flight Scout also inserts/updates `tracked_flights`. The scheduler container re-queries those routes each day and writes idempotent rows into `flight_price_snapshots` for later analytics.

**Note:** `fast-flights` scrapes Google Flights. Datacenter IPs may get blocked; set `FLIGHT_SCRAPER_INTEGRATION=brightdata` or `searchapi` if that happens.

## Recent changes

See [DEVELOPMENT.md](DEVELOPMENT.md).
