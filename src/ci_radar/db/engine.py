"""Database connections."""

from collections.abc import Iterator
from contextlib import contextmanager

from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, make_url


def build_engine(database_url: SecretStr) -> Engine:
    """Create an engine. No connection is opened until it is first used."""
    url = make_url(database_url.get_secret_value())
    if url.drivername == "postgresql":  # plain URLs would select the old psycopg2 driver
        url = url.set(drivername="postgresql+psycopg")
    return create_engine(
        url,
        pool_pre_ping=True,  # replace connections that died, e.g. after a database restart
        hide_parameters=True,  # keep row values out of error messages and logs
        connect_args={"connect_timeout": 5},
    )


@contextmanager
def open_engine(database_url: SecretStr) -> Iterator[Engine]:
    """An engine whose connections are closed at the end of the `with` block."""
    engine = build_engine(database_url)
    try:
        yield engine
    finally:
        engine.dispose()
