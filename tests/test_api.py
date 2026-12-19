from fastapi.testclient import TestClient

from ci_radar import __version__
from ci_radar.api.app import create_app


def test_healthz_reports_ok_and_version():
    client = TestClient(create_app())

    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}


def test_interactive_docs_are_disabled():
    client = TestClient(create_app())

    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
