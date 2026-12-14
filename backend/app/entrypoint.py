"""Container entrypoints: migrate, then run API, scheduler, or Discord bot."""

from __future__ import annotations

import subprocess
import sys

from loguru import logger


def migrate() -> None:
    """Apply Alembic migrations."""
    logger.info("Running Alembic migrations")
    subprocess.check_call(
        [sys.executable, "-m", "alembic", "-c", "backend/alembic.ini", "upgrade", "head"],
    )


def run_api() -> None:
    """Migrate then start the FastAPI server."""
    migrate()
    from app.main import run

    run()


def run_scheduler() -> None:
    """Migrate then start the APScheduler worker."""
    migrate()
    from app.worker.scheduler import run

    run()


def run_discord() -> None:
    """Start the Discord channel adapter (no DB migrations)."""
    from app.channels.discord_bot import run

    run()


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "api"
    if cmd == "api":
        run_api()
    elif cmd == "scheduler":
        run_scheduler()
    elif cmd == "discord":
        run_discord()
    elif cmd == "migrate":
        migrate()
    else:
        raise SystemExit(f"Unknown command: {cmd}")
