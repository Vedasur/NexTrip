"""APScheduler worker that runs the daily flight price scout."""

from __future__ import annotations

import asyncio

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from loguru import logger

from app.core.config import get_settings
from app.core.logging import setup_logging
from app.services.price_tracker import run_daily_price_scout


async def _job() -> None:
    try:
        await run_daily_price_scout()
    except Exception:
        logger.exception("Unhandled error in daily price scout job")


async def _serve() -> None:
    settings = get_settings()
    setup_logging(settings.log_level)
    scheduler = AsyncIOScheduler(timezone="UTC")
    hour = settings.flight_scout_cron_hour
    scheduler.add_job(
        _job,
        trigger="cron",
        hour=hour,
        minute=0,
        id="daily_flight_price_scout",
        replace_existing=True,
    )
    scheduler.start()
    logger.info(
        "Flight price scheduler started (daily at {:02d}:00 UTC)",
        hour,
    )
    # Keep the process alive.
    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        scheduler.shutdown(wait=False)


def run() -> None:
    """Console script entrypoint for the scheduler container."""
    asyncio.run(_serve())


if __name__ == "__main__":
    run()
