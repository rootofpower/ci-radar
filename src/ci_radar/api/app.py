"""FastAPI application factory."""

from fastapi import FastAPI

from ci_radar import __version__


def create_app() -> FastAPI:
    """Build the FastAPI application.

    A factory (instead of a module-level `app`) lets tests build a fresh app
    with their own settings, and keeps import time free of side effects.
    """
    app = FastAPI(
        title="ci-radar",
        version=__version__,
        docs_url=None,  # no interactive docs on a server that receives webhooks
        redoc_url=None,
    )

    @app.get("/healthz", tags=["ops"])
    def healthz() -> dict[str, str]:
        """Liveness probe: the process is up and serving HTTP."""
        return {"status": "ok", "version": __version__}

    return app
