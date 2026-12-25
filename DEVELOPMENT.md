# DEVELOPMENT

## [2026-12-25 01:05] - CONFIG

### Changes
- Split the release workflow's single `deploy` job into `deploy-backend` and `deploy-discord-bot`. Each job pins only its own image in the GitOps overlay and records its own GitHub Deployment.
- Backend Deployment environment is `production-backend` with URL `https://nextrip.vedasur.com`. Discord bot Deployment environment is `production-discord-bot` with the Discord install URL.
- Each deploy job creates a GitHub Release: `backend-vX.Y.Z` (marked latest) and `discord-bot-vX.Y.Z` (not latest). Notes include the component link plus generated changelog. A release that already exists is skipped, so a rollback dispatch does not duplicate it.
- README Deployment section now describes the two Deployments and two Releases.

### Files Modified
- `.github/workflows/release.yml`
- `README.md`
- `DEVELOPMENT.md`

### Rationale
A single `production` environment could only show one URL, so the Discord bot had no Deployment or Release of its own. Splitting the jobs gives each component a Deployment link and a Releases-page entry while still shipping both from one `v*.*.*` tag.

### Breaking Changes
The GitHub environment `production` is no longer used. Create `production-backend` and `production-discord-bot`, allow `v*.*.*` tags and `main` on both, and copy `GITOPS_DEPLOY_KEY` into each. After the first successful split release, the old `production` environment can be deleted.

### Next Steps
- Create the two GitHub environments and add `GITOPS_DEPLOY_KEY` to each before the next release tag.

## [2026-12-25 00:30] - DOCS

### Changes
- Rewrote `README.md` as a high-level developer guide: what NexTrip is, tech stack, local setup (Docker Compose and uv), API summary, optional Discord bot, Langfuse tracing, and the ArgoCD GitOps deployment.
- Removed low-level internals (full env var table, agent routing details, Open WebUI account recovery, deploy-key setup). These live in `.env.example`, the code, and the workflow files.

### Files Modified
- `README.md`
- `DEVELOPMENT.md`

### Rationale
The README had grown into a detailed internal reference. Developers who want to run the app need a short, readable entry point.

### Breaking Changes
None

## [2026-12-25 00:15] - FEATURE

### Changes
- Release workflow now deploys after GHCR publish: pins the semver image tag (no `v`) for `nextrip-backend` and `nextrip-discord-bot` in `Vedasur/apps-k3s-config`, pushes to `main`, and records a GitHub `production` deployment for `https://nextrip.vedasur.com`.
- The deploy job checks out the GitOps repo with the `production` environment secret `GITOPS_DEPLOY_KEY`, verifies the Kustomize render, skips the commit when the tags are already pinned, and rebases/retries if `main` moved.
- After the GitOps push, the job polls `https://nextrip.vedasur.com/health`. That public endpoint is Open WebUI, so a green check means the GitOps pin landed and the site responded, not that the new backend pods are ready.
- Documented the one-time deploy-key / environment setup and rollback via `workflow_dispatch` of an older `v*.*.*` tag.

### Files Modified
- `.github/workflows/release.yml`
- `README.md`
- `DEVELOPMENT.md`

### Rationale
Image publish alone left the GitHub Deployments page empty and required a manual tag bump in the GitOps repo. ArgoCD already auto-syncs `apps-k3s-config` `main`, so the release pipeline can pin the live tags and let the cluster roll out.

### Breaking Changes
`workflow_dispatch` of an existing tag now also deploys that version to production.

### Next Steps
- Add the write deploy key on `Vedasur/apps-k3s-config`, create the NexTrip `production` environment, and store `GITOPS_DEPLOY_KEY`.
- Run Release manually for `v0.2.0` and confirm the first Deployments entry. The next new tag tests the GitOps push.

## [2026-12-24 23:20] - BUGFIX

### Changes
- Open WebUI title, tags, follow-up, and similar background prompts are now answered with one LLM call instead of the supervisor graph.
- Those prompts are no longer appended to the LangGraph checkpoint for the chat. A title prompt's "respond only with JSON" instruction had been saved into memory, so the next traveler question could come back as `{"title": ...}` or `{"tags": ...}` instead of a travel answer.
- Task calls are traced in Langfuse as `open-webui-task` with a `task` tag, on the same chat session. Traveler turns stay `nextrip-turn`.
- Discord requests are unchanged. No new settings or dependencies.

### Files Modified
- `backend/app/api/v1/openai_compat.py`
- `README.md`
- `DEVELOPMENT.md`

### Rationale
Open WebUI uses the same `/v1/chat/completions` endpoint and chat id for background tasks as for the traveler conversation. The gateway treated every request as a user turn, which polluted memory and made production replies fail after the first message.

### Breaking Changes
None. Existing chats that already stored a task prompt should be started again; this change does not rewrite saved checkpoints. Custom Open WebUI templates that omit `### Task:` or `<chat_history>` are not detected.

### Next Steps
- Deploy a new backend release, then start a new Open WebUI chat and confirm the answer, title, tags, and follow-ups.

## [2026-12-24 15:20] - FEATURE

### Changes
- Added a Deal Finder specialist that searches SerpApi `google_flights_deals` from a departure city or airport and returns the top 5 deals by default (or `deals_count` when the traveler asks).
- Deals are always priced in EUR. Ranking is highest discount, then lowest price; deals without discount data come last.
- Reused `resolve_airport` for multi-airport departure cities, including an “all airports” comma-separated `departure_id`.
- Switched the default flight currency from USD to EUR and added `FLIGHT_DEALS_DEFAULT_RESULTS`.
- Updated supervisor/responder prompts, gateway progress lines, Discord help, and Langfuse prompt docs.

### Files Modified
- `backend/app/tools/flight_deals.py` (new)
- `backend/app/agents/deal_finder.py` (new)
- `backend/app/agents/tool_results.py` (new)
- `backend/app/agents/flight_scout.py`, `planner.py`, `prompts.py`, `schemas.py`, `state.py`, `supervisor.py`, `graph.py`, `responder.py`
- `backend/app/core/config.py`, `backend/app/api/v1/openai_compat.py`
- `bot/nextrip_bot/discord_bot.py`
- `tests/backend/conftest.py`, `tests/backend/fakes.py` (offline harness isolation only)
- `.env.example`, `README.md`, `DEVELOPMENT.md`

### Rationale
Travelers asked for discounted flights from a departure city without naming a destination. Google Flights Deals needs IATA codes, so the existing airport resolver and picker are reused.

### Breaking Changes
Default fare currency is now EUR. An existing `FLIGHT_DEFAULT_CURRENCY=USD` in `.env` still overrides the new default. Langfuse users must create `nextrip-deal-finder` and update `nextrip-supervisor` and `nextrip-responder`.

### Next Steps
- Paste the new Langfuse prompt text and start a new chat to test deals.
- If `.env` still has `FLIGHT_DEFAULT_CURRENCY=USD`, change it to `EUR`.

## [2026-12-24 13:55] - FEATURE

### Changes
- Added an offline backend test suite that drives the real supervisor graph, advisor, planner, flight scout, tools, and `/v1` gateway with a scripted chat model and canned SerpApi/Tavily responses.
- The suite covers routing, trip-state memory, specialist tool loops, node failure replies, bearer auth, and streaming completions. Chart analyst, Discord, and the chat UIs are out of scope.
- GitHub Actions now runs `uv run --locked pytest` in the reusable checks workflow, so pull requests and release tags must pass the suite before images are built or published.

### Files Modified
- `tests/backend/conftest.py`, `fakes.py`, `test_routing.py`, `test_specialists.py`, `test_failures.py`, `test_gateway.py`
- `pyproject.toml`, `backend/pyproject.toml`, `uv.lock`
- `.github/workflows/checks.yml`, `.dockerignore`
- `README.md`, `DEVELOPMENT.md`

### Rationale
Agent wiring can break without a live model. The suite keeps the graph, prompts, and tool code real, and fails when a scripted reply is unused or a node falls back unexpectedly.

### Breaking Changes
None. Re-running the existing `v0.1.0` tag with `workflow_dispatch` will fail until that tag contains this suite.

### Dependencies
- Added (dev): `pytest`, `pytest-asyncio`

### Next Steps
- Mark the `Backend tests` check as required in GitHub branch protection if merges should be blocked when it fails.

## [2026-12-24 13:45] - REFACTOR

### Changes
- Replaced the deprecated `langgraph.prebuilt.create_react_agent` with `langchain.agents.create_agent` in all four specialists.
- Advisor, planner and flight scout use `ProviderStrategy(..., strict=True)`. Chart analyst uses `ToolStrategy`, so strict mode is not forced onto the chart MCP tool schemas.
- Specialist prompt loaders now return the system message plus run metadata, which keeps the Langfuse prompt-to-generation link.

### Files Modified
- `backend/app/agents/advisor.py`, `planner.py`, `flight_scout.py`, `chart_analyst.py`, `prompts.py`
- `backend/pyproject.toml`, `uv.lock`
- `README.md`, `DEVELOPMENT.md`

### Rationale
`create_react_agent` is deprecated in LangGraph 1.x.

### Breaking Changes
None for API consumers. Specialists no longer make a separate LLM call for structured output, so that output is now produced with the system prompt. In Langfuse traces, the model step inside an agent is named `model` instead of `agent`.

### Dependencies
- Added: `langchain` (previously installed only indirectly)

### Next Steps
- Run a chart request against the real `chart-mcp` service; it was only tested with a stand-in tool.

## [2026-12-24 12:58] - REFACTOR

### Changes
- Removed the `dict` branch for the Advisor's `structured_response`. `response_format=DestinationBrief` returns a `DestinationBrief` instance, so the branch never ran.

### Files Modified
- `backend/app/agents/advisor.py`
- `DEVELOPMENT.md`

### Rationale
Dead code suggested the model could return two different types.

### Breaking Changes
None.

## [2026-12-19 23:20] - CONFIG

### Changes
- Split CI into reusable `checks.yml` and `images.yml`, plus `ci.yml` on pull requests and `main`.
- CI now builds backend and Discord bot images and smoke-tests them (`GET /health`, bot exits 0 when `DISCORD_ENABLED=false`) without pushing to GHCR.
- Checks fail if `backend/app/main.py` does not declare `GET /health`. The backend smoke test requires that endpoint to return `"status":"ok"`.
- Release still publishes those two images on `v*.*.*` tags; added `workflow_dispatch` to rebuild an existing tag.
- Pinned gitleaks to `v8.30.1` and refreshed GitHub Action majors.
- Documented that `chart-mcp` stays a GitOps/public-runtime service (`node` + `@antv/mcp-server-chart`) and is not a NexTrip GHCR artifact.

### Files Modified
- `.github/workflows/ci.yml` (new)
- `.github/workflows/checks.yml` (new)
- `.github/workflows/images.yml` (new)
- `.github/workflows/release.yml`
- `README.md`
- `DEVELOPMENT.md`

### Rationale
ArgoCD needs verified backend and bot images. Tag-only CI could publish a broken Dockerfile. chart-mcp is a public AntV package, so the cluster can run it without a NexTrip image build.

### Breaking Changes
None. Published image names and tags are unchanged.

### Next Steps
- Point ArgoCD Image Updater (or manifest pins) at the GHCR tags/digests.
- Add GitOps manifests for postgres, chart-mcp, backend, Open WebUI, and the optional Discord bot.
- Make GHCR packages public, or add a pull secret for ArgoCD.

## [2026-12-17 23:25] - FEATURE

### Changes
- Bundled an OurAirports-derived IATA dataset (`backend/app/data/airports.csv`, ~4k scheduled-service airports) plus a stdlib refresh script `backend/scripts/build_airports.py`.
- Added `resolve_airport` tool (`backend/app/tools/airports.py`) with exact IATA / city / substring / fuzzy matching and statuses: resolved, multiple_airports, ambiguous_city, not_found.
- Flight Scout resolves city/airport names before searching; multi-airport cities prompt a numbered choice (or “all” via comma-separated codes). `search_flights` validates IATA codes and accepts multi-code origins/destinations.
- Trip state keeps human-readable `origin`/`destination` and stores codes in `origin_airport`/`destination_airport`. `FlightSearchResult.airport_choices` carries the picker payload.
- Updated supervisor, flight-scout, and responder fallback prompts for airport resolution and selection UX.

### Files Modified
- `backend/scripts/build_airports.py`
- `backend/app/data/airports.csv`
- `backend/app/tools/airports.py`
- `backend/app/tools/flights.py`
- `backend/app/agents/state.py`
- `backend/app/agents/schemas.py`
- `backend/app/agents/supervisor.py`
- `backend/app/agents/flight_scout.py`
- `backend/app/agents/prompts.py`
- `bot/nextrip_bot/discord_bot.py`
- `README.md`
- `DEVELOPMENT.md`

### Rationale
Travelers ask for flights by city name, not IATA codes. Embedding a lookup list and a resolve tool lets the bot pick (or help pick) the right airport without inventing codes.

### Breaking Changes
None for API consumers. If Langfuse is enabled, update `nextrip-supervisor`, `nextrip-flight-scout`, and `nextrip-responder` prompts in the Langfuse UI to match the new local fallbacks — otherwise the old production prompts keep being served.

### Next Steps
- Optionally add metro-area aliases (e.g. map “New York” → JFK,LGA,EWR including Newark).
- Sync Langfuse production prompts with the new airport-resolution text.

## [2026-12-17 23:15] - BUGFIX

### Changes
- Discord bot now converts Markdown pipe tables in answers into aligned monospace code blocks (`_tables_to_codeblocks`), stripping `**`/`__`/backtick markup from cells.
- A run of `|...|` lines is only treated as a table once it contains a `|---|` separator row; fenced code blocks are left untouched.
- Applied to every answer send/edit path (live streaming edits, finalized chunks, `_send_chunks`), capped at Discord's 2000-char message limit.

### Files Modified
- `bot/nextrip_bot/discord_bot.py`
- `README.md`
- `DEVELOPMENT.md`

### Rationale
Discord doesn't render Markdown tables, so responder answers with tables (e.g. flight/hotel comparisons) showed raw pipes and dashes. This is a bot-side safety net; Open WebUI still receives real tables.

### Breaking Changes
None.

### Next Steps
- Pass `x-source` into the graph and tell the responder to avoid tables (and use bare image URLs instead of `![...](...)`) for Discord.
- While streaming, a table can briefly show raw until its separator row arrives.

## [2026-12-17 23:10] - FEATURE

### Changes
- Added a Discord `/help` slash command (ephemeral embed) describing NexTrip's specialists, how to interact (mention → thread, DMs, in-thread follow-ups), example prompts, and flight-search required parameters.
- Bare `help` / `/help` / `!help` messages (via mention or DM) get the same embed without an LLM call.
- Slash commands are synced in `setup_hook`; `/help` respects the guild/channel allowlists.
- Refactored `_allowed` into a reusable `_location_allowed(guild, channel)`.

### Files Modified
- `bot/nextrip_bot/discord_bot.py`
- `README.md`
- `DEVELOPMENT.md`

### Rationale
Users had no discoverable way to learn what the bot can do or how to talk to it.

### Breaking Changes
None. The invite URL now needs the `applications.commands` scope (and Embed Links) for `/help` to appear; re-invite the bot if it was added without it. Global command sync can take a few minutes to show up.

### Dependencies
None.

## [2026-12-17 21:50] - FEATURE

### Changes
- Replaced `fast-flights` scraping with SerpApi `engine=google_flights` (`search_flights` tool): top N options (default 10), cabin/trip/stops filters, and `price_insights` with date-normalized `price_history`.
- Required-parameter gating: supervisor asks for missing origin/destination/outbound date/trip type/travel class/(return date for round-trip) before routing to Flight Scout; tool returns `missing_parameters` without spending SerpApi credits if called incomplete.
- Added AntV `@antv/mcp-server-chart` as compose service `chart-mcp` (streamable HTTP) and a `chart_analyst` specialist that loads tools via `langchain-mcp-adapters`, returning image URLs embedded by the responder as markdown images.
- Removed the flight watchlist / daily price cron entirely: deleted SQLAlchemy models, Alembic, APScheduler worker, flight REST endpoints (`/api/v1/flights/*`), and related deps. Postgres remains only for LangGraph checkpoints.
- Renamed shared state `flight_watch` → `flight_search`; added `trip_type`, `travel_class`, `stops`, `max_results`, and `charts` to trip state / router decision.
- Extracted shared `serpapi_get` helper used by TripAdvisor and Google Flights tools.

### Files Modified
- `backend/app/tools/serpapi.py` (new), `backend/app/tools/flights.py`, `backend/app/tools/tripadvisor.py`, `backend/app/tools/charts.py` (new)
- `backend/app/agents/schemas.py`, `state.py`, `prompts.py`, `supervisor.py`, `responder.py`, `flight_scout.py`, `chart_analyst.py` (new), `graph.py`
- `backend/app/api/v1/openai_compat.py`, `backend/app/api/v1/schemas.py`
- `backend/app/core/config.py`, `backend/app/core/logging.py`
- `backend/app/main.py`, `backend/app/entrypoint.py`, `backend/pyproject.toml`
- `chart-mcp/Dockerfile` (new), `docker-compose.yml`
- Deleted `backend/app/db/`, `backend/alembic/`, `backend/alembic.ini`, `backend/app/services/`, `backend/app/worker/`, `backend/app/api/v1/endpoints/`
- `.env.example`, `uv.lock`, `README.md`, `DEVELOPMENT.md`

### Rationale
SerpApi already powers TripAdvisor in this repo and exposes Google Flights plus built-in price insights, so a local scrape + daily snapshot database was redundant. Charting via MCP keeps visualization out of the Python image while still showing images in Open WebUI / Discord.

### Breaking Changes
- `GET /api/v1/flights/tracked` and `GET /api/v1/flights/{id}/history` removed.
- Scheduler service / `nextrip-scheduler` / `FLIGHT_SCOUT_CRON_HOUR` / `FLIGHT_SCRAPER_INTEGRATION` / Bright Data / SearchApi settings removed.
- `DATABASE_URL` (async SQLAlchemy) removed; only `DATABASE_URL_SYNC` remains for the checkpointer.
- Langfuse prompt variables: `flight_watch` → `flight_search`; add `charts` and create `nextrip-chart-analyst`.
- Flight tool renamed `scout_flights` → `search_flights`.

### Dependencies
- Added: `langchain-mcp-adapters` (+ MCP transitive deps)
- Removed: `fast-flights`, `apscheduler`, `sqlalchemy[asyncio]`, `asyncpg`, `alembic`, `greenlet`

### Next Steps
- Update Langfuse production prompts to match the new variable names and `nextrip-chart-analyst`.
- Optionally enable `FLIGHT_DEEP_SEARCH=true` if browser-parity fares matter more than latency.

## [2026-12-16 23:12] - BUGFIX

### Changes
- Silenced the harmless Pydantic `UserWarning` for OpenAI structured-output `message.parsed` (`Expected none` vs real model like `FlightWatchSummary`).
- Routed remaining Python warnings through Loguru via `logging.captureWarnings(True)` and an `InterceptHandler` on `py.warnings`.

### Files Modified
- `backend/app/core/logging.py`
- `README.md`
- `DEVELOPMENT.md`

### Rationale
`chat.completions.with_raw_response.parse()` drops the generic type, so serializers see a model in a field typed as `None`. The structured response itself is correct; the warning was noise that bypassed Loguru.

### Breaking Changes
None

### Next Steps
None

## [2026-12-16 23:15] - FEATURE

### Changes
- Split the Discord bot into a uv workspace member (`bot/nextrip_bot`) with its own slim `BotSettings`, Dockerfile, and dependencies (`discord-py`, `httpx`, `loguru`, `pydantic-settings`).
- Converted the repo to a uv workspace root (`pyproject.toml` members: `backend`, `bot`) with shared `uv.lock`; backend package is now `nextrip-backend`.
- Removed Discord settings and `run_discord` from the backend; compose `discord-bot` builds from `bot/Dockerfile`.
- Added GitHub Actions release workflow on `v*.*.*` tags: main-ancestor guard, gitleaks secret/env scans, `uv lock --check`, then matrix publish of `nextrip-backend` and `nextrip-discord-bot` to GHCR for ArgoCD.

### Files Modified
- `pyproject.toml`, `uv.lock`
- `backend/pyproject.toml`, `backend/Dockerfile`, `backend/app/entrypoint.py`, `backend/app/core/config.py`
- `bot/pyproject.toml`, `bot/Dockerfile`, `bot/nextrip_bot/**` (new)
- Deleted `backend/app/channels/`
- `docker-compose.yml`
- `.github/workflows/release.yml`, `.gitleaks.toml` (new)
- `.env.example`, `README.md`, `DEVELOPMENT.md`

### Rationale
Keep the Discord adapter deployable as a separate image that only talks HTTP to the backend `/v1` gateway, and automate tagged image publishes so ArgoCD GitOps can roll out releases without building in-cluster.

### Breaking Changes
- `uv run nextrip-discord` / Discord settings live under the `bot/` package; `python -m app.entrypoint discord` is gone.
- Compose `discord-bot` no longer uses `backend/Dockerfile`.
- Published image names are `ghcr.io/vedasur/nextrip-backend` and `ghcr.io/vedasur/nextrip-discord-bot` (not a single shared image).

### Next Steps
- Configure ArgoCD Image Updater (or manifest pins) against the GHCR tags.
- Optionally make GHCR packages public, or add a pull secret for ArgoCD.

## [2026-12-16 22:55] - CONFIG

### Changes
- Added `LANGFUSE_ENVIRONMENT` setting (default `development`), passed to `Langfuse(environment=...)` so traces are no longer filed under Langfuse's `default` environment.
- Validated against Langfuse's naming rules (lowercase, digits, `-`/`_`, max 40 chars, not starting with `langfuse`) so a bad value fails at startup instead of being rejected by Langfuse.
- Startup log line now includes the environment.

### Files Modified
- `backend/app/core/config.py`
- `backend/app/core/observability.py`
- `.env.example`, `.env`
- `README.md`

### Rationale
Separate dev / staging / production traces in the Langfuse UI.

### Breaking Changes
None. New traces appear under `development` unless `LANGFUSE_ENVIRONMENT` is set; existing traces stay under `default`.

## [2026-12-16 22:46] - CONFIG

### Changes
- Enabled Open WebUI authentication (`WEBUI_AUTH=true`) with public registration disabled (`ENABLE_SIGNUP=false`).
- Added `WEBUI_SECRET_KEY` (required), `ENABLE_LOGIN_FORM=true`, and `DEFAULT_USER_ROLE=pending` to the `open-webui` Compose service.
- Documented first-admin creation, adding users via Admin Panel / API, auth volume migration, and admin password recovery.

### Files Modified
- `docker-compose.yml`
- `.env.example`
- `.env` (local only; not committed)
- `README.md`
- `DEVELOPMENT.md`

### Rationale
Require a login for the chat UI and keep account creation admin-only so the instance is not open to anonymous or self-registered users.

### Breaking Changes
- Open WebUI now requires login; anonymous access is gone.
- Enabling auth on an existing `WEBUI_AUTH=false` install requires deleting `nextrip_open_webui_data` (Open WebUI chat history and local settings are wiped; Postgres is untouched).

### Next Steps
- Create the first admin account at http://localhost:3000 after the volume reset.
- Re-add the `nextrip` connection under Admin → Settings → Connections if the model list is empty.

## [2026-12-14 22:55] - FEATURE

### Changes
- Discord bot now calls `/v1/chat/completions` with `stream: true` and consumes SSE progress + answer tokens.
- Posts a live status message (“Working on it…” + recent agent/tool steps), then streams the final reply into message(s) with throttled edits.
- On success, status becomes “Done in Ns”; on failure before any answer, status is replaced with the apology; mid-answer failures append an interrupted note.
- New setting `DISCORD_STREAM_EDIT_INTERVAL` (default `1.5`) caps Discord message edit rate.

### Files Modified
- `backend/app/channels/discord_bot.py`
- `backend/app/core/config.py`
- `.env.example`
- `README.md`
- `DEVELOPMENT.md`

### Rationale
A Discord turn could sit on a silent typing indicator for ~1–2 minutes while the multi-agent graph ran. Streaming the existing gateway think-block progress and responder tokens improves perceived latency without changing agent latency.

### Breaking Changes
None.

### Next Steps
- Optionally lower reasoning effort / use a faster model for supervisor + responder to cut wall-clock time.
- Optionally skip the post-specialist supervisor hop when only one specialist ran.

## [2026-12-14 22:37] - FEATURE

### Changes
- Shared `/v1` gateway now serves both Open WebUI and Discord: bearer auth on `/v1`, generic `x-chat-id` / `x-user-id` / `x-source` headers, and Langfuse tags of `nextrip` + channel source.
- New Discord channel adapter (`discord.py`) that forwards mentions and DMs to `POST /v1/chat/completions`, opens a Discord thread on channel mentions, uses the thread/DM id as the LangGraph `thread_id`, and serializes concurrent turns per chat with an asyncio lock.
- New `discord-bot` Compose service + `nextrip-discord` / `python -m app.entrypoint discord` entrypoint (exits cleanly when `DISCORD_ENABLED=false`).
- Added `discord.py` dependency via uv.

### Files Modified
- `backend/app/core/config.py`
- `backend/app/api/deps.py`
- `backend/app/api/v1/openai_compat.py`
- `backend/app/channels/__init__.py` (new)
- `backend/app/channels/discord_bot.py` (new)
- `backend/app/entrypoint.py`
- `docker-compose.yml`
- `pyproject.toml` / `uv.lock`
- `.env.example`
- `README.md`
- `DEVELOPMENT.md`

### Rationale
Keep one OpenAI-compatible gateway as the single entry into the LangGraph agent so Open WebUI and Discord share conversation memory and auth without a second brain.

### Breaking Changes
`/v1/models` and `/v1/chat/completions` now require `Authorization: Bearer <BACKEND_API_KEY>`. Open WebUI already sends `OPENAI_API_KEYS` from `BACKEND_API_KEY`, so existing Compose setups keep working if that env var is set.

### Next Steps
- Restrict Discord replies to a configured user allowlist if the bot is invited to a public server.

## [2026-12-14 22:35] - BUGFIX

### Changes
- TripAdvisor place details (`tripadvisor_place`) are fetched in parallel with a 25 s timeout instead of sequentially with 60 s. SerpApi's place engine was taking ~100 s and returning 503, so a hotel search could block for minutes.
- When place details fail, the hotel/restaurant is kept using its search-result data (title, rating, reviews) with `price: null`, instead of being dropped.
- SerpApi HTTP errors are raised as a sanitized `RuntimeError` (engine + status code). httpx's own error message embeds the request URL, which contains `api_key`, so it could leak into logs or tool messages sent to the LLM.
- Planner fallback prompt: treat a null price as "pricing unavailable" and say so.

### Files Modified
- `backend/app/tools/tripadvisor.py`
- `backend/app/agents/prompts.py`

### Rationale
`httpx.ReadTimeout` on place details during "hotels in Lisbon under 120 EUR"; with sequential 60 s calls the planner stalled and lost every hotel whose details failed.

### Breaking Changes
None. Hotels may now be returned with `price: null` when SerpApi place details are unavailable, so the budget filter can't exclude them.

### Next Steps
- Add the null-price rule to the `nextrip-planner` prompt in Langfuse.
- If `tripadvisor_place` stays unreliable, consider SerpApi `google_hotels` for nightly prices.

## [2026-12-14 22:25] - BUGFIX

### Changes
- `/v1/chat/completions` now reads Open WebUI's `X-OpenWebUI-Chat-Id` header for the LangGraph thread id. Previously only `x-chat-id` was read, so every Open WebUI chat fell back to a hash of the first user message — two chats starting with the same text (even from different users) shared one checkpoint.
- Hash fallback now includes the user id.
- Supervisor fallback prompt: re-delegate to a specialist when its brief is empty or the user repeats/refines a search, instead of finishing from stale state.

### Files Modified
- `backend/app/api/v1/openai_compat.py`
- `backend/app/agents/prompts.py`
- `README.md`

### Rationale
After the TripAdvisor parsing fix, re-asking "Find me well-rated hotels in Lisbon under 120 EUR per night" in a new chat loaded the old checkpoint with an empty `stay_plan`, and the supervisor answered "no results" without calling the planner.

### Breaking Changes
Existing conversations that relied on the first-message hash get a new thread id (they start with fresh memory).

### Next Steps
- Add the same "re-delegate when the brief is empty" exception to the `nextrip-supervisor` prompt in Langfuse.

## [2026-12-14 22:21] - BUGFIX

### Changes
- `search_hotels` / `search_restaurants` always returned 0 results: SerpApi's `tripadvisor` engine returns hits under `places` (with `title`), but the tool read `locations` / `organic_results`. Now parses `places`.
- Skip hits whose `place_type` doesn't match the category (`ACCOMMODATION` for hotels, `EATERY` for restaurants) so city/attraction entries don't consume `tripadvisor_place` lookups.
- Log SerpApi `error` responses (bad key, no credits) instead of silently returning an empty list.
- Planner fallback prompt: stop after two consecutive empty searches instead of retrying with reworded queries (each retry costs a SerpApi credit).

### Files Modified
- `backend/app/tools/tripadvisor.py`
- `backend/app/agents/prompts.py`

### Rationale
The planner looped five times on "Lisbon hotels" with "Found 0 hotels" each time, wasting credits and returning no stay plan.

### Breaking Changes
None.

### Next Steps
- Add the "stop after two empty searches" rule to the `nextrip-planner` prompt in Langfuse.
- Budget filter compares TripAdvisor offer prices without currency conversion; revisit if results stay thin.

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
