import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from ci_radar import __version__
from ci_radar.api.app import create_app
from ci_radar.config import ServerSettings


@pytest.fixture
def offline_client() -> TestClient:
    """An app whose database does not exist (port 1 refuses connections)."""
    settings = ServerSettings(
        database_url=SecretStr("postgresql://nobody:x@127.0.0.1:1/none"),
        webhook_secret=SecretStr("test-webhook-secret"),
    )
    return TestClient(create_app(settings))


def test_healthz_works_without_a_database(offline_client: TestClient):
    response = offline_client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}


def test_readyz_fails_without_a_database(offline_client: TestClient):
    assert offline_client.get("/readyz").status_code == 503


@pytest.mark.db
def test_readyz_works_with_a_database(client: TestClient):
    assert client.get("/readyz").json() == {"status": "ready"}


def test_interactive_docs_are_disabled(offline_client: TestClient):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert offline_client.get(path).status_code == 404
