# NexTrip

NexTrip is an AI trip planner. You chat with it, and a LangGraph supervisor sends each request to the right specialist agent:

- **Advisor**: destination research (best season, budget, visas, downsides) via [Tavily](https://tavily.com/)
- **Vacation Planner**: hotels and restaurants via [SerpApi TripAdvisor](https://serpapi.com/tripadvisor-search-api)
- **Flight Scout**: live flight options and price history via [SerpApi Google Flights](https://serpapi.com/google-flights-api)
- **Deal Finder**: discounted flights from a departure city via [SerpApi Google Flights Deals](https://serpapi.com/google-flights-deals-api)
- **Chart Analyst**: price charts via [AntV MCP Server Chart](https://github.com/antvis/mcp-server-chart)

The backend exposes an OpenAI-compatible `/v1` API. [Open WebUI](https://github.com/open-webui/open-webui) is the main chat UI, and an optional Discord bot uses the same API.

## Tech stack

- **Python 3.12**, managed with [uv](https://docs.astral.sh/uv/) (workspace with `backend` and `bot` packages)
- **LangGraph / LangChain** agents on an OpenAI-compatible chat model
- **FastAPI + Uvicorn** backend
- **PostgreSQL** for conversation memory (LangGraph checkpoints)
- **Open WebUI** chat frontend, plus an optional **discord.py** bot
- **Langfuse** for tracing and prompt management
- **Docker Compose** locally; **GHCR images + ArgoCD GitOps** in production

## Project structure

```
backend/        FastAPI app, agents, tools, OpenAI-compatible /v1 gateway
bot/            Discord bot (talks to the backend over /v1)
chart-mcp/      AntV chart MCP server image
tests/backend/  Offline test suite (no external API calls)
.github/        CI and release workflows
docker-compose.yml
.env.example
```

## Running locally

### Prerequisites

- Docker with Docker Compose
- [uv](https://docs.astral.sh/uv/) (only needed to run outside Docker or to run tests)
- API keys: an OpenAI-compatible LLM key, [Tavily](https://tavily.com/), and [SerpApi](https://serpapi.com/)

### 1. Configure

```bash
cp .env.example .env
```

At minimum, fill in:

| Variable | What it is |
| --- | --- |
| `OPENAI_API_KEY` | LLM provider key (`OPENAI_MODEL` / `OPENAI_BASE_URL` to change model or provider) |
| `TAVILY_API_KEY` | Destination research |
| `SERPAPI_API_KEY` | Flights, deals, hotels, restaurants |
| `BACKEND_API_KEY` | Any random string; Open WebUI and the bot use it to call `/v1` |
| `WEBUI_SECRET_KEY` | Open WebUI session key: `python -c "import secrets; print(secrets.token_hex(32))"` |

Everything else (flight defaults, chart server, Discord, Langfuse) is optional and documented in [`.env.example`](.env.example).

### 2. Start the stack

```bash
docker compose up --build
```

| Service | URL | Role |
| --- | --- | --- |
| `open-webui` | http://localhost:3000 | Chat UI |
| `backend` | http://localhost:8000 (docs at `/docs`) | Agents + `/v1` API |
| `chart-mcp` | http://localhost:1122/mcp | Chart generation |
| `postgres` | localhost:5432 | Conversation memory |
| `discord-bot` | n/a | Exits immediately unless `DISCORD_ENABLED=true` |

Open http://localhost:3000, create the admin account (the first sign-up on a fresh volume becomes admin, and sign-ups are closed after that), then pick the **`nextrip`** model and start chatting. If the model list is empty, add a connection under **Admin → Settings → Connections** with URL `http://backend:8000/v1` and your `BACKEND_API_KEY`.

### Running without Docker

```bash
uv sync
uv run nextrip-api       # backend on :8000
uv run nextrip-discord   # optional Discord bot
```

The backend uses Postgres through `DATABASE_URL_SYNC` and falls back to in-memory memory if it can't connect.

### Tests

```bash
uv run pytest
```

The suite runs the real agent graph and `/v1` gateway with a scripted LLM and canned API data, so it needs no keys or network.

## API

All `/v1` routes need `Authorization: Bearer <BACKEND_API_KEY>`.

- `GET /v1/models`: lists the `nextrip` model
- `POST /v1/chat/completions`: chat with the agents (supports `stream: true`)
- `GET /health`: health check

Send an `x-chat-id` header to keep a conversation's memory across requests. Open WebUI does this for you.

## Discord bot (optional)

1. Create a bot in the [Discord Developer Portal](https://discord.com/developers/applications), enable the **Message Content Intent**, and invite it with the `bot` and `applications.commands` scopes.
2. Set `DISCORD_ENABLED=true` and `DISCORD_BOT_TOKEN` in `.env`, then run `docker compose up -d discord-bot`.

Mention the bot in a channel (it replies in a thread) or DM it. `/help` shows usage.

## Observability: Langfuse

NexTrip is wired to [Langfuse](https://langfuse.com/) for tracing. Each chat turn becomes a `nextrip-turn` trace with nested spans for the supervisor, every specialist, tool calls, and LLM calls. Traces are grouped into one session per chat and tagged with the source (`open-webui` or `discord`).

Agent system prompts are also managed in Langfuse (prompts named `nextrip-*`, label `production`). If Langfuse is off or unreachable, the backend falls back to the local prompts in [`backend/app/agents/prompts.py`](backend/app/agents/prompts.py).

To enable it locally, set `LANGFUSE_ENABLED=true`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, and optionally `LANGFUSE_HOST` and `LANGFUSE_ENVIRONMENT` in `.env`.

## Deployment

Production runs on my personal k3s cluster, deployed with **ArgoCD** using GitOps. Two ways to use it:

- **Web app:** [nextrip.vedasur.com](https://nextrip.vedasur.com) (accounts are created by the admin)
- **Discord:** [![Add NexTrip to Discord](https://img.shields.io/badge/Add%20to-Discord-5865F2?logo=discord&logoColor=white)](https://discord.com/oauth2/authorize?client_id=1582149876383486086&scope=bot%20applications.commands&permissions=309237730304)

You need **Manage Server** on a Discord server to install the bot there. Then mention `@NexTrip` in a channel or DM it, and use `/help` for examples.

How a release reaches the cluster:

1. Pull requests and pushes to `main` run CI: secret scanning, lockfile check, tests, and Docker image smoke builds.
2. Pushing a `vX.Y.Z` tag on `main` publishes `ghcr.io/vedasur/nextrip-backend` and `ghcr.io/vedasur/nextrip-discord-bot` to GHCR.
3. Two deploy jobs then pin that version in the GitOps repo [`Vedasur/apps-k3s-config`](https://github.com/Vedasur/apps-k3s-config) (`manifests/nextrip/overlays/prod`), one image each:
   - **Backend** (`production-backend`): GitHub Deployment links to [Open WebUI](https://nextrip.vedasur.com). GitHub Release `backend-vX.Y.Z`.
   - **Discord bot** (`production-discord-bot`): GitHub Deployment links to the [Discord install URL](https://discord.com/oauth2/authorize?client_id=1582149876383486086&scope=bot%20applications.commands&permissions=309237730304). GitHub Release `discord-bot-vX.Y.Z`.
4. ArgoCD auto-syncs that repo and rolls out the new versions.

```bash
git tag v1.2.3 && git push origin v1.2.3
```

To roll back, run the Release workflow manually on an older `v*.*.*` tag. Existing GitHub Releases are left as they are. See [`.github/workflows/release.yml`](.github/workflows/release.yml) for details.

## Changelog

See [DEVELOPMENT.md](DEVELOPMENT.md).
