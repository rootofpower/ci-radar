"""FastAPI application factory."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from ci_radar import __version__
from ci_radar.api.webhook import build_router
from ci_radar.config import ServerSettings
from ci_radar.db.engine import build_engine

logger = logging.getLogger(__name__)


def create_app(settings: ServerSettings) -> FastAPI:
    """Build the FastAPI application.

    A factory (instead of a module-level `app`) lets tests build a fresh app
    with their own settings, and keeps import time free of side effects.
    """
    engine = build_engine(settings.database_url)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        engine.dispose()  # close database connections on shutdown

    app = FastAPI(
        lifespan=lifespan,
        title="ci-radar",
        version=__version__,
        docs_url=None,  # no interactive docs on a server that receives webhooks
        redoc_url=None,
        openapi_url=None,
    )

    @app.get("/healthz", tags=["ops"])
    def healthz() -> dict[str, str]:
        """Liveness probe: the process is up. It must not depend on the database,
        or a database outage would make Kubernetes restart healthy pods."""
        return {"status": "ok", "version": __version__}

    @app.get("/readyz", tags=["ops"])
    def readyz() -> dict[str, str]:
        """Readiness probe: the process can do useful work, so it may get traffic."""
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except SQLAlchemyError as error:
            logger.warning("not ready: %s", type(error).__name__)
            raise HTTPException(503, "database unavailable") from None
        return {"status": "ready"}

    app.include_router(build_router(engine, settings.webhook_secret))
    return app
