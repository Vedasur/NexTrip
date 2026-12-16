"""Loguru setup and stdlib InterceptHandler."""

from __future__ import annotations

import logging
import sys
import warnings

from loguru import logger


class InterceptHandler(logging.Handler):
    """Route stdlib logging records into Loguru."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            level: str | int = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno

        frame, depth = logging.currentframe(), 2
        while frame and frame.f_code.co_filename == logging.__file__:
            frame = frame.f_back  # type: ignore[assignment]
            depth += 1

        logger.opt(depth=depth, exception=record.exc_info).log(
            level, record.getMessage()
        )


def setup_logging(log_level: str = "INFO") -> None:
    """Configure Loguru sinks and intercept third-party loggers."""
    # OpenAI structured-output parse wraps ParsedChatCompletion without the
    # generic type, so message.parsed is typed as None but holds a real model.
    # Serializing that object emits a harmless Pydantic UserWarning.
    warnings.filterwarnings(
        "ignore",
        message=r"(?s)Pydantic serializer warnings:.*field_name='parsed'",
        category=UserWarning,
    )

    logger.remove()
    logger.add(
        sys.stderr,
        level=log_level.upper(),
        backtrace=True,
        diagnose=False,
        enqueue=True,
        format=(
            "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
            "<level>{level: <8}</level> | "
            "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
            "<level>{message}</level>"
        ),
    )

    logging.root.handlers = [InterceptHandler()]
    logging.root.setLevel(log_level.upper())

    logging.captureWarnings(True)
    warnings_logger = logging.getLogger("py.warnings")
    warnings_logger.handlers = [InterceptHandler()]
    warnings_logger.propagate = False

    for name in (
        "uvicorn",
        "uvicorn.error",
        "uvicorn.access",
        "fastapi",
        "sqlalchemy",
        "httpx",
        "apscheduler",
    ):
        logging.getLogger(name).handlers = [InterceptHandler()]
        logging.getLogger(name).propagate = False
