"""Alembic entry point. `ci_radar.db.migrate` passes in an open connection."""

from alembic import context

from ci_radar.db.models import Base

context.configure(connection=context.config.attributes["connection"], target_metadata=Base.metadata)
with context.begin_transaction():
    context.run_migrations()
