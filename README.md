# NexTrip

LangGraph trip planner and advisor. A supervisor orchestrator talks to the user, keeps a shared trip state, and delegates to specialists:

1. **Advisor** — destination research via [Tavily](https://tavily.com/) (best time, budget, low season, visa/accessibility, cities, duration, downsides)
2. **Vacation Planner** — hotels & restaurants via [SerpApi TripAdvisor](https://serpapi.com/tripadvisor-search-api) (budget filter, rating rank)
3. **Flight Scout** — live options via [SerpApi Google Flights](https://serpapi.com/google-flights-api) (top N options + `price_insights` / price history)
4. **Chart Analyst** — charts from flight data via [AntV MCP Server Chart](https://github.com/antvis/mcp-server-chart) (images embedded in the reply)

Chat UIs talk to a shared OpenAI-compatible `/v1` gateway on the FastAPI backend: **[Open WebUI](https://github.com/open-webui/open-webui)** and an optional **Discord** bot (mentions + DMs).

## Tech stack

| Layer | Choice |
| --- | --- |
| Agents | LangGraph supervisor + `create_react_agent` specialists |
| LLM | OpenAI-compatible chat model (`OPENAI_MODEL`, default `gpt-6.1-terra`) |
| API | FastAPI + Uvicorn |
| Config | pydantic-settings |
| Logging | Loguru (+ InterceptHandler for stdlib/uvicorn/py.warnings; filters harmless OpenAI `parsed` serializer warning) |
| Memory | PostgreSQL via LangGraph `AsyncPostgresSaver` (conversation checkpoints only) |
| Flights | SerpApi `engine=google_flights` (options + price insights) |
| Research | Tavily Search |
| Hotels/restaurants | SerpApi `tripadvisor` + `tripadvisor_place` |
| Charts | `@antv/mcp-server-chart` over streamable HTTP (`langchain-mcp-adapters`) |
| Observability | Langfuse Cloud (prompt management + tracing) |
| Packaging | uv workspace + Docker Compose |
| Chat UI | Open WebUI |
| Discord | discord.py adapter → `/v1` gateway (separate `bot/` package) |
| CI/CD | GitHub Actions release on `v*.*.*` tags → GHCR |

## Project structure

```
pyproject.toml              # uv workspace root (members: backend, bot)
uv.lock                     # shared lockfile
backend/
  pyproject.toml            # nextrip-backend package
  Dockerfile
  app/
    main.py                 # FastAPI app + lifespan / checkpointer
    entrypoint.py           # api entry
    core/                   # settings, logging, Langfuse observability
    agents/                 # supervisor graph + specialists + prompts.py
    tools/                  # Tavily, TripAdvisor, SerpApi flights, chart MCP client
    api/v1/                 # OpenAI-compat gateway
chart-mcp/
  Dockerfile                # AntV mcp-server-chart (streamable HTTP)
bot/
  pyproject.toml            # nextrip-bot package (slim deps)
  Dockerfile
  nextrip_bot/              # Discord adapter (HTTP client → /v1)
docker-compose.yml          # postgres, chart-mcp, backend, open-webui, discord-bot
.github/workflows/release.yml
.gitleaks.toml
.env.example
```

There is no Streamlit `/frontend` — Open WebUI (port 3000) and the optional Discord bot are the chat frontends.

## Setup (uv)

```bash
# Install uv if needed: https://docs.astral.sh/uv/
cp .env.example .env
# fill OPENAI_API_KEY, TAVILY_API_KEY, SERPAPI_API_KEY, …

uv sync   # installs both workspace members into .venv
```

Local API (Postgres must be reachable via `DATABASE_URL_SYNC` for the LangGraph checkpointer; falls back to in-memory if unavailable):

```bash
uv run nextrip-api
# or: uv run --package nextrip-backend python -m app.entrypoint api
```

Discord bot only (backend must be reachable at `GATEWAY_BASE_URL`):

```bash
# requires DISCORD_ENABLED=true and DISCORD_BOT_TOKEN in .env
uv run nextrip-discord
# or: uv run --package nextrip-bot python -m nextrip_bot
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
| `SERPAPI_API_KEY` | TripAdvisor + Google Flights |
| `DATABASE_URL_SYNC` | Sync DSN for LangGraph Postgres checkpointer |
| `BACKEND_API_KEY` | Bearer key required by `/v1` (Open WebUI + Discord) |
| `WEBUI_SECRET_KEY` | Open WebUI JWT signing key (required; generate with `python -c "import secrets; print(secrets.token_hex(32))"`) |
| `FLIGHT_DEFAULT_CURRENCY` | Default fare currency (default `USD`) |
| `FLIGHT_DEFAULT_RESULTS` | Default number of flight options (default `10`) |
| `FLIGHT_DEEP_SEARCH` | SerpApi `deep_search` (default `false`) |
| `FLIGHT_LOCALE_HL` / `FLIGHT_LOCALE_GL` | Google Flights language / country |
| `CHART_MCP_ENABLED` | Load AntV chart tools (default `true`) |
| `CHART_MCP_URL` | Streamable HTTP MCP URL (default `http://chart-mcp:1122/mcp`) |
| `CHART_MCP_TIMEOUT` | MCP HTTP timeout seconds (default `60`) |
| `GATEWAY_BASE_URL` | Base URL the Discord bot uses for `/v1` (default `http://backend:8000`) |
| `DISCORD_ENABLED` | `true` to run the Discord adapter |
| `DISCORD_BOT_TOKEN` | Discord bot token |
| `DISCORD_ALLOWED_GUILD_IDS` | Optional comma-separated guild allowlist (empty = all) |
| `DISCORD_ALLOWED_CHANNEL_IDS` | Optional comma-separated channel allowlist (empty = all) |
| `DISCORD_REPLY_IN_THREADS` | Open a thread on channel mentions (default `true`) |
| `DISCORD_REQUEST_TIMEOUT` | HTTP timeout seconds for `/v1` calls (default `600`) |
| `DISCORD_STREAM_EDIT_INTERVAL` | Min seconds between Discord message edits while streaming (default `1.5`) |
| `LANGFUSE_ENABLED` | `true` to load remote prompts and emit traces |
| `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` | Langfuse Cloud project keys |
| `LANGFUSE_HOST` | Default `https://cloud.langfuse.com` |
| `LANGFUSE_ENVIRONMENT` | Trace environment in Langfuse (default `development`; lowercase, digits, `-`/`_`, max 40 chars, must not start with `langfuse`) |
| `LANGFUSE_PROMPT_LABEL` | Prompt label to fetch (default `production`) |
| `LANGFUSE_PROMPT_CACHE_TTL` | Prompt cache TTL seconds (default `60`) |

## Running with Docker Compose

```bash
cp .env.example .env   # fill secrets
docker compose up --build
```

Services:

| Service | URL / role | Image |
| --- | --- | --- |
| `backend` | http://localhost:8000 — agent API + OpenAI-compat `/v1` gateway | `backend/Dockerfile` |
| `chart-mcp` | http://localhost:1122/mcp — AntV chart generation MCP | `chart-mcp/Dockerfile` |
| `open-webui` | http://localhost:3000 — chat UI | `ghcr.io/open-webui/open-webui:main` |
| `discord-bot` | Discord mentions/DMs → `/v1` (no-op exit if `DISCORD_ENABLED=false`) | `bot/Dockerfile` |
| `postgres` | localhost:5432 — LangGraph conversation checkpoints | `postgres:16-alpine` |

Open WebUI is pre-wired with:

- `OPENAI_API_BASE_URLS=http://backend:8000/v1`
- `OPENAI_API_KEYS` from `BACKEND_API_KEY`
- `ENABLE_FORWARD_USER_INFO_HEADERS=true` (forwards `X-OpenWebUI-User-Id` for Langfuse user attribution and `X-OpenWebUI-Chat-Id` so each chat gets its own memory thread)
- Authentication enabled (`WEBUI_AUTH=true`); public registration disabled (`ENABLE_SIGNUP=false`)
- Ollama disabled

Select the **`nextrip`** model in Open WebUI and chat. If the model list is empty after first boot (PersistentConfig), add the connection under **Admin → Settings → Connections** with base URL `http://backend:8000/v1` and the `BACKEND_API_KEY` value.

### Open WebUI accounts

Open WebUI requires a login. Public self-registration is off; an admin creates every account.

1. **First admin (fresh volume only):** open http://localhost:3000 and use **Create Admin Account**. That first account becomes Admin and sign-ups stay closed afterward.
2. **Add a user (UI):** avatar menu → **Admin Panel** → **Users** → **+** (Add User). Fill name, email, password, and set Role to `user` (default `pending` blocks access until approved). Share the email/password with them; they can change the password under Settings → Account.
3. **Add a user (API):** create an API key under Settings → Account → API Keys, then:

```bash
curl -X POST http://localhost:3000/api/v1/auths/add \
  -H "Authorization: Bearer <admin-api-key>" \
  -H "Content-Type: application/json" \
  -d '{"name":"Jane","email":"jane@example.com","password":"<strong-password>","role":"user"}'
```

Manage existing accounts under Admin Panel → Users (change role, approve `pending`, delete). Keep **New Sign Ups** off under Admin Panel → Settings → Authentication; a UI toggle overrides the compose `ENABLE_SIGNUP` value after first boot.

**Auth migration note:** Open WebUI only enables authentication on a database with no users. Switching from `WEBUI_AUTH=false` requires deleting the `nextrip_open_webui_data` volume (`docker compose down && docker volume rm nextrip_open_webui_data`), which wipes Open WebUI chat history and local settings. Postgres agent memory is untouched.

**Lost admin password:** stop the stack, then run an Alpine container with the volume mounted, generate a bcrypt hash with `htpasswd -bnBC 10 "" <new-password>`, and `UPDATE auth SET password='<hash>' WHERE email='<admin-email>';` in `/data/webui.db`.

### Discord bot setup

1. Create an application at [Discord Developer Portal](https://discord.com/developers/applications) → Bot → copy the token into `DISCORD_BOT_TOKEN`.
2. Enable the privileged **Message Content Intent** under Bot → Privileged Gateway Intents.
3. Invite the bot with scope `bot` and permissions: View Channels, Send Messages, Send Messages in Threads, Create Public Threads, Read Message History.
4. In `.env` set `DISCORD_ENABLED=true` and restart `discord-bot` (`docker compose up -d discord-bot`).

Usage: mention the bot in a channel (it opens a thread and keeps that conversation as one LangGraph thread), continue chatting in the thread without mentioning, or DM the bot. While the agents work, the bot edits a status message with live progress, then streams the final answer.

## Release / CI

Pushing a semver tag matching `v*.*.*` (for example `v1.2.3`) on a commit that is already on `main` runs [`.github/workflows/release.yml`](.github/workflows/release.yml):

1. **Checks** — tag must be an ancestor of `origin/main`; `.env` must not be tracked; `uv lock --check`; [gitleaks](https://github.com/gitleaks/gitleaks) scans git history and the working tree (config in [`.gitleaks.toml`](.gitleaks.toml)).
2. **Build & push** — publishes both images to GHCR with tags `1.2.3`, `1.2`, `1`, `v1.2.3`, the full git SHA, and `latest`:
   - `ghcr.io/vedasur/nextrip-backend`
   - `ghcr.io/vedasur/nextrip-discord-bot`

ArgoCD / Image Updater can pin on those tags (or digests from the workflow summary). No GitOps repo writes happen in this pipeline.

```bash
git tag v1.2.3
git push origin v1.2.3
```

Packages need `packages: write` (granted by the workflow) and, for private images, ArgoCD needs a pull credential for `ghcr.io`.

## Langfuse (prompts + tracing)

NexTrip loads agent system prompts from [Langfuse Cloud](https://cloud.langfuse.com) and traces every graph turn (supervisor, specialists, tools, LLM calls) into one Langfuse **session** per Open WebUI chat (`langfuse_session_id` = thread id).

### Enable

1. Create a project in Langfuse Cloud and copy the public/secret keys.
2. In `.env` set:
   ```bash
   LANGFUSE_ENABLED=true
   LANGFUSE_PUBLIC_KEY=pk-lf-...
   LANGFUSE_SECRET_KEY=sk-lf-...
   LANGFUSE_HOST=https://cloud.langfuse.com
   LANGFUSE_ENVIRONMENT=development
   ```
3. Create the **text** prompts below with label **`production`**.
4. Restart the backend. Traces appear under Langfuse → Tracing; prompt versions link to generations via `langfuse_prompt` metadata.

If Langfuse is disabled, unreachable, or a prompt is missing, NexTrip falls back to the local prompt text in `backend/app/agents/prompts.py` and keeps serving requests.

### Prompts to create in the Langfuse UI

Create six **Text** prompts with label **production**. Local fallbacks (source of truth when Langfuse is off) live in [`backend/app/agents/prompts.py`](backend/app/agents/prompts.py):

| Langfuse name | Variables |
| --- | --- |
| `nextrip-supervisor` | `{{trip_state}}`, `{{advisor_brief}}`, `{{stay_plan}}`, `{{flight_search}}`, `{{charts}}` |
| `nextrip-advisor` | none |
| `nextrip-planner` | none |
| `nextrip-flight-scout` | none |
| `nextrip-chart-analyst` | none |
| `nextrip-responder` | `{{reply_brief}}`, `{{trip_state}}`, `{{advisor_brief}}`, `{{stay_plan}}`, `{{flight_search}}`, `{{charts}}` |

In Langfuse, variables use double braces (`{{var}}`). Do not use single `{...}` anywhere else (LangChain would treat it as a variable).

### What a trace looks like

Each `POST /v1/chat/completions` creates a run named `nextrip-turn` with tags `nextrip` plus the channel (`open-webui` or `discord` from `x-source`). Nested spans cover the supervisor routing call and any specialist ReAct loops (LLM + tools). Sessions group by chat thread; user id comes from `x-user-id` / `X-OpenWebUI-User-Id`.

## API endpoints

### OpenAI-compatible gateway (Open WebUI + Discord)

All `/v1` routes require `Authorization: Bearer <BACKEND_API_KEY>`.

- `GET /v1/models` — advertises model id `nextrip`
- `POST /v1/chat/completions` — runs the supervisor graph (supports `stream: true`)

When `stream: true`, the backend streams OpenAI-style SSE via LangGraph `astream_events`:
1. A collapsible `<think>…</think>` block with live progress (which agent is running, tool queries, short result summaries). Open WebUI renders this as a reasoning section.
2. The final answer token-by-token from the **responder** node (plain text, not structured JSON).

The Discord bot calls the same endpoint with `stream: true`. It posts a live status message (agent/tool progress from the think block), then streams the final answer into follow-up message(s) with throttled edits (`DISCORD_STREAM_EDIT_INTERVAL`).

Thread / memory: prefers `x-chat-id` or `X-OpenWebUI-Chat-Id`, then body `chat_id`, then a hash of the user id + first user message. Discord sends the Discord thread/DM channel id as `x-chat-id`. Optional `x-user-id` / `x-source` headers label the Langfuse session. State is checkpointed in Postgres when available.

### Health

- `GET /health`

Interactive docs: http://localhost:8000/docs

## Agent behavior

```text
User → Supervisor (classify + update trip facts)
         ├─ Advisor       → Tavily → DestinationBrief → Supervisor
         ├─ Planner       → SerpApi TripAdvisor → StayPlan → Supervisor
         ├─ Flight Scout  → SerpApi google_flights → FlightSearchResult → Supervisor
         └─ Chart Analyst → AntV MCP charts → ChartGallery → Supervisor
Supervisor → finish → Responder (plain-text reply + markdown images) → user
```

Shared `TripState` carries origin/destination/dates/trip_type/travel_class/budget plus the latest specialist briefs so the orchestrator does not re-ask known facts. The supervisor writes a reply brief in `reasoning`; the responder turns it into the final message.

### Flight search requirements

Before searching, the supervisor (and the `search_flights` tool as a safety net) require:

- origin + destination (IATA preferred)
- outbound date (`YYYY-MM-DD`)
- trip type (`one-way` or `round-trip`)
- travel class (`economy`, `premium-economy`, `business`, or `first`)
- return date when the trip is round-trip

Optional defaults: adults=1, children=0, stops=any, currency from settings, **max_results=10** (the traveler can ask for a different count). If anything required is missing, the agent asks instead of calling SerpApi.

Price history comes from SerpApi `price_insights` on the same search — there is no local flight watchlist or daily cron.

### Charts

After a flight search is in state, the traveler can ask for a chart (for example price history over time). The chart analyst calls AntV MCP tools and stores image URLs; the responder embeds them as `![title](url)`.

## Recent changes

See [DEVELOPMENT.md](DEVELOPMENT.md).
