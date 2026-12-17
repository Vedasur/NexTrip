"""Container entrypoints: run the API process."""

from __future__ import annotations

import sys


def run_api() -> None:
    """Start the FastAPI server."""
    from app.main import run

    run()


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "api"
    if cmd == "api":
        run_api()
    else:
        raise SystemExit(f"Unknown command: {cmd}")
