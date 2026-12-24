"""Fixtures that run the real agent graph without the LLM or live APIs."""

from __future__ import annotations

import os
import socket
from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest

# Dummy settings, applied before the app is imported. Environment variables
# override .env, so a developer's local keys are never used by the suite.
os.environ.update(
    {
        "OPENAI_API_KEY": "sk-test",
        "TAVILY_API_KEY": "tvly-test",
        "SERPAPI_API_KEY": "serpapi-test",
        "BACKEND_API_KEY": "test-backend-key",
        "LANGFUSE_ENABLED": "false",
        "CHART_MCP_ENABLED": "false",
        "DATABASE_URL_SYNC": "postgresql://nextrip:nextrip@127.0.0.1:1/nextrip",
    }
)

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import MemorySaver

from app.agents.graph import build_graph, reset_graph
from app.core.config import get_settings
from fakes import ApiStub, ScriptedChatModel, ScriptExhausted

AGENT_MODULES = (
    "app.agents.supervisor",
    "app.agents.advisor",
    "app.agents.planner",
    "app.agents.flight_scout",
    "app.agents.deal_finder",
    "app.agents.chart_analyst",
    "app.agents.responder",
)

_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
_real_connect = socket.socket.connect
_real_connect_ex = socket.socket.connect_ex


def _host_of(address: Any) -> str:
    if isinstance(address, tuple) and address:
        return str(address[0])
    return str(address)


def _guarded_connect(self: socket.socket, address: Any) -> Any:
    host = _host_of(address)
    if host not in _LOCAL_HOSTS:
        raise RuntimeError(f"Test tried to open a network connection to {host}")
    return _real_connect(self, address)


def _guarded_connect_ex(self: socket.socket, address: Any) -> Any:
    host = _host_of(address)
    if host not in _LOCAL_HOSTS:
        raise RuntimeError(f"Test tried to open a network connection to {host}")
    return _real_connect_ex(self, address)


@pytest.fixture(autouse=True)
def _isolate(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Keep every test offline, on dummy settings, and away from Langfuse."""
    get_settings.cache_clear()
    monkeypatch.setattr(socket.socket, "connect", _guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", _guarded_connect_ex)
    monkeypatch.setattr(
        "langgraph.checkpoint.postgres.aio.AsyncPostgresSaver.from_conn_string",
        _refuse_postgres,
    )
    yield
    get_settings.cache_clear()
    reset_graph()


def _refuse_postgres(*_args: Any, **_kwargs: Any) -> Any:
    raise RuntimeError("Postgres is disabled in the offline test suite")


@pytest.fixture
def models(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, ScriptedChatModel]]:
    """One scripted model per agent. An unscripted call fails the test."""
    scripted = {
        "supervisor": ScriptedChatModel(),
        "advisor": ScriptedChatModel(),
        "planner": ScriptedChatModel(),
        "flight_scout": ScriptedChatModel(),
        "deal_finder": ScriptedChatModel(),
        "chart_analyst": ScriptedChatModel(),
        "responder": ScriptedChatModel(),
    }

    for module in AGENT_MODULES:
        name = module.rsplit(".", 1)[-1]
        monkeypatch.setattr(module + ".get_chat_model", lambda name=name: scripted[name])

    yield scripted

    leftovers = {
        name: len(model.responses) for name, model in scripted.items() if model.responses
    }
    if leftovers:
        pytest.fail(f"Scripted model replies were never used: {leftovers}")


@pytest.fixture
def apis(monkeypatch: pytest.MonkeyPatch) -> ApiStub:
    """Replace SerpApi and Tavily with canned responses."""
    stub = ApiStub()
    monkeypatch.setattr("app.tools.tripadvisor.serpapi_get", stub.serpapi_get)
    monkeypatch.setattr("app.tools.flights.serpapi_get", stub.serpapi_get)
    monkeypatch.setattr("app.tools.flight_deals.serpapi_get", stub.serpapi_get)

    async def _tavily(self: Any, query: str, **kwargs: Any) -> dict[str, Any]:
        return await stub.tavily_search(query, **kwargs)

    monkeypatch.setattr(
        "langchain_tavily._utilities.TavilySearchAPIWrapper.raw_results_async",
        _tavily,
    )
    return stub


@pytest.fixture
def graph(models: dict[str, ScriptedChatModel], apis: ApiStub):
    """Compiled supervisor graph with in-memory checkpoints."""
    return build_graph(checkpointer=MemorySaver())


async def run_turn(graph: Any, text: str, thread_id: str = "thread-1") -> dict[str, Any]:
    """Run one user turn and return the graph result."""
    return await graph.ainvoke(
        {"messages": [HumanMessage(content=text)]},
        config={"configurable": {"thread_id": thread_id}, "recursion_limit": 25},
    )


async def visited_nodes(graph: Any, text: str, thread_id: str = "thread-1") -> list[str]:
    """Run one turn and return the node names in execution order."""
    nodes: list[str] = []
    async for update in graph.astream(
        {"messages": [HumanMessage(content=text)]},
        config={"configurable": {"thread_id": thread_id}, "recursion_limit": 25},
        stream_mode="updates",
    ):
        nodes.extend(update)
    return nodes


@pytest.fixture
async def client(models: dict[str, ScriptedChatModel], apis: ApiStub) -> AsyncIterator[Any]:
    """HTTP client against the FastAPI app, with lifespan started."""
    import httpx

    from app.main import create_app

    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            yield http
