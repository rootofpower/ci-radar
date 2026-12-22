"""Shared fixtures. Database tests use the same PostgreSQL image as compose."""

import json
import re
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError
from testcontainers.core.container import DockerContainer

from ci_radar.api.app import create_app
from ci_radar.classify.rules import RuleSet, load_rules
from ci_radar.config import ServerSettings
from ci_radar.db.engine import build_engine, open_engine
from ci_radar.db.migrate import upgrade
from ci_radar.db.models import Base
from ci_radar.worker import Handler, build_handlers

ROOT = Path(__file__).parent.parent
SECRET = "test-webhook-secret"  # noqa: S105


@pytest.fixture(scope="session")
def database_url() -> Iterator[SecretStr]:
    compose = (ROOT / "deploy/compose/compose.yaml").read_text()
    match = re.search(r"image: (postgres:\S+)", compose)
    assert match, "no postgres image in compose.yaml"
    container = (
        DockerContainer(match[1]).with_env("POSTGRES_PASSWORD", "test").with_exposed_ports(5432)
    )
    with container:
        host, port = container.get_container_host_ip(), container.get_exposed_port(5432)
        url = SecretStr(f"postgresql://postgres:test@{host}:{port}/postgres")
        _wait_until_ready(url)
        yield url


def _wait_until_ready(url: SecretStr) -> None:
    """Wait for a real connection. "Ready" in the container's log comes too early: the
    image first runs a temporary server that does not listen on the network."""
    deadline = time.monotonic() + 60
    with open_engine(url) as engine:
        while True:
            try:
                with engine.connect():
                    return
            except OperationalError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.1)


@pytest.fixture(scope="session")
def migrated_engine(database_url: SecretStr) -> Iterator[Engine]:
    engine = build_engine(database_url)
    upgrade(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def engine(migrated_engine: Engine) -> Engine:
    """An engine for an empty database."""
    tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
    with migrated_engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY"))
    return migrated_engine


@pytest.fixture
def client(engine: Engine, database_url: SecretStr) -> Iterator[TestClient]:
    settings = ServerSettings(database_url=database_url, webhook_secret=SecretStr(SECRET))
    with TestClient(create_app(settings)) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def webhook_fixtures() -> list[dict[str, Any]]:
    paths = sorted((ROOT / "fixtures/webhooks").glob("*.json"))
    assert paths
    return [json.loads(path.read_text()) for path in paths]


@pytest.fixture(scope="session")
def ruleset() -> RuleSet:
    return load_rules(ROOT / "rules")


@pytest.fixture
def handlers(ruleset: RuleSet) -> dict[str, Handler]:
    """The worker's real handlers, without access to GitHub."""
    return build_handlers(None, ruleset)
