"""The 24-hour demonstration refresh, run from inside the application.

A cron entry would be the ordinary answer, but this has to work identically on
a laptop and on whatever it is eventually hosted on, and most small hosting
plans have no cron. So the application starts one background task that wakes
up, asks whether a refresh is due, and sleeps again.

Deliberately small. It owns no schedule of its own: the timestamp lives in the
database, so restarting the process does not restart the clock and two workers
cannot refresh twice in a row.

Switched off by DEMO_REFRESH_ENABLED. Anything holding real data must switch it
off, because what this does to a database is not recoverable.
"""

import asyncio
import logging

from backend.core.config import settings
from backend.database.session import SessionLocal
from backend.services import demo_refresh

logger = logging.getLogger(__name__)

# How often to wake and check, not how often to refresh. Short enough that a
# refresh lands near its due time, long enough to cost nothing.
CHECK_INTERVAL_SECONDS = 30 * 60


async def _loop() -> None:
    while True:
        try:
            await asyncio.sleep(CHECK_INTERVAL_SECONDS)
            await asyncio.to_thread(_check_once)
        except asyncio.CancelledError:
            raise
        except Exception:
            # A failed refresh must never stop the loop, and must never take
            # the application with it. Log and try again in half an hour.
            logger.exception("demo refresh check failed")


def _check_once() -> None:
    db = SessionLocal()
    try:
        if demo_refresh.is_due(db):
            logger.info("demo refresh is due, running it")
            demo_refresh.refresh_demo_data(db)
    finally:
        db.close()


def start(app) -> None:
    """Attach the loop to the application, if it is wanted."""
    if not settings.DEMO_REFRESH_ENABLED:
        logger.info("demo refresh is disabled")
        return

    @app.on_event("startup")
    async def _start_demo_refresh() -> None:  # pragma: no cover - wiring
        app.state.demo_refresh_task = asyncio.create_task(_loop())
        logger.info(
            "demo refresh scheduled every %s hours",
            demo_refresh.REFRESH_INTERVAL_HOURS,
        )

    @app.on_event("shutdown")
    async def _stop_demo_refresh() -> None:  # pragma: no cover - wiring
        task = getattr(app.state, "demo_refresh_task", None)
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
