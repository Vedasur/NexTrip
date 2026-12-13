"""NexTrip FastAPI application entrypoint."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger

from app.agents.graph import build_graph, reset_graph
from app.api.v1.endpoints.flights import router as flights_router
from app.api.v1.openai_compat import router as openai_router
from app.api.v1.schemas import HealthOut
from app.core.config import get_settings
from app.core.logging import setup_logging
from app.core.observability import init_langfuse, shutdown_langfuse


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Configure logging, Langfuse, Postgres checkpointer, and compiled graph."""
    settings = get_settings()
    setup_logging(settings.log_level)
    logger.info("Starting {} (model={})", settings.app_name, settings.openai_model)
    init_langfuse()

    checkpointer_cm: Any = None
    checkpointer = None
    try:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

        checkpointer_cm = AsyncPostgresSaver.from_conn_string(
            settings.database_url_sync
        )
        checkpointer = await checkpointer_cm.__aenter__()
        await checkpointer.setup()
        logger.info("AsyncPostgresSaver ready")
    except Exception:
        logger.exception(
            "Postgres checkpointer unavailable; falling back to MemorySaver"
        )
        from langgraph.checkpoint.memory import MemorySaver

        checkpointer = MemorySaver()

    app.state.checkpointer = checkpointer
    app.state.graph = build_graph(checkpointer=checkpointer)
    app.state.checkpointer_cm = checkpointer_cm

    try:
        yield
    finally:
        reset_graph()
        shutdown_langfuse()
        if checkpointer_cm is not None:
            await checkpointer_cm.__aexit__(None, None, None)
        logger.info("Shutdown complete")


def create_app() -> FastAPI:
    """Application factory."""
    settings = get_settings()
    app = FastAPI(title=settings.app_name, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(openai_router, prefix="/v1")
    app.include_router(flights_router)

    @app.get("/health", response_model=HealthOut)
    async def health() -> HealthOut:
        return HealthOut(app=settings.app_name)

    return app


app = create_app()


def run() -> None:
    """Console script entrypoint for uvicorn."""
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8000,
        reload=False,
    )


if __name__ == "__main__":
    run()
