"""Run Alembic migrations from code: the container image has no alembic.ini or shell."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, text

# Any constant works; it only has to be the same in every ci-radar process.
_MIGRATION_LOCK = 7_203_411


def upgrade(engine: Engine) -> None:
    """Bring the schema to the newest version. Safe to run repeatedly and concurrently."""
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    with engine.begin() as connection:
        # Two replicas starting together must not migrate at the same time.
        connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _MIGRATION_LOCK})
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
