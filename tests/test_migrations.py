import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine

from ci_radar.db.migrate import upgrade
from ci_radar.db.models import Base

pytestmark = pytest.mark.db


def test_migrations_produce_exactly_the_models(engine: Engine):
    upgrade(engine)  # a second run changes nothing

    with engine.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []
