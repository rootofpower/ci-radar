import runpy
from importlib.metadata import version
from typing import Any

import pytest
import uvicorn
from fastapi import FastAPI
from pydantic import SecretStr
from typer.testing import CliRunner

from ci_radar import cli
from ci_radar.github.client import GitHubError
from ci_radar.ingest.backfill import BackfillResult

runner = CliRunner()


@pytest.fixture
def server_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CI_RADAR_DATABASE_URL", "postgresql://nobody:x@127.0.0.1:1/none")
    monkeypatch.setenv("CI_RADAR_WEBHOOK_SECRET", "test-webhook-secret")


def test_version_flag_prints_installed_package_version():
    result = runner.invoke(cli.app, ["--version"])

    assert result.exit_code == 0
    assert result.stdout.strip() == f"ci-radar {version('ci-radar')}"


def test_no_arguments_shows_help():
    result = runner.invoke(cli.app, [])

    # Click exits with code 2 when it prints help because a command is missing.
    assert result.exit_code == 2
    assert "serve" in result.output


@pytest.mark.usefixtures("server_env")
def test_serve_starts_uvicorn_with_given_host_and_port(monkeypatch: pytest.MonkeyPatch):
    calls: list[dict[str, Any]] = []

    def fake_run(app: object, **kwargs: Any) -> None:
        calls.append({"app": app, **kwargs})

    monkeypatch.setattr(uvicorn, "run", fake_run)

    result = runner.invoke(cli.app, ["serve", "--host", "0.0.0.0", "--port", "9000"])  # noqa: S104

    assert result.exit_code == 0, result.output
    assert len(calls) == 1
    assert isinstance(calls[0]["app"], FastAPI)
    assert calls[0]["host"] == "0.0.0.0"  # noqa: S104
    assert calls[0]["port"] == 9000
    assert calls[0]["server_header"] is False


@pytest.mark.usefixtures("server_env")
def test_serve_binds_to_localhost_by_default(monkeypatch: pytest.MonkeyPatch):
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: calls.append(kw))

    result = runner.invoke(cli.app, ["serve"])

    assert result.exit_code == 0, result.output
    assert calls[0]["host"] == "127.0.0.1"


def test_python_dash_m_entrypoint(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.setattr("sys.argv", ["ci-radar", "--version"])

    with pytest.raises(SystemExit) as excinfo:
        runpy.run_module("ci_radar", run_name="__main__")

    assert excinfo.value.code == 0
    assert capsys.readouterr().out.startswith("ci-radar ")


def test_serve_refuses_to_start_without_a_strong_secret(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("CI_RADAR_DATABASE_URL", raising=False)
    monkeypatch.setenv("CI_RADAR_WEBHOOK_SECRET", "short")

    result = runner.invoke(cli.app, ["serve"])

    assert result.exit_code == 2
    assert "CI_RADAR_DATABASE_URL" in result.output
    assert "CI_RADAR_WEBHOOK_SECRET" in result.output
    assert "short\n" not in result.output


@pytest.mark.db
def test_migrate_command(database_url: SecretStr, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("CI_RADAR_DATABASE_URL", database_url.get_secret_value())

    result = runner.invoke(cli.app, ["migrate"])

    assert result.exit_code == 0, result.output


@pytest.mark.usefixtures("server_env")
def test_backfill_reports_the_result(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("CI_RADAR_GITHUB_TOKEN", "test-token")
    monkeypatch.setattr(cli, "run_backfill", lambda *args: BackfillResult(runs=3, jobs=5))

    result = runner.invoke(cli.app, ["backfill", "--repo", "example-org/shop"])

    assert result.exit_code == 0, result.output
    assert "example-org/shop: 3 runs" in result.output


@pytest.mark.usefixtures("server_env")
def test_backfill_reports_github_errors(monkeypatch: pytest.MonkeyPatch):
    def fail(*args: object) -> BackfillResult:
        raise GitHubError("HTTP 404 for /repos/example-org/shop", 404)

    monkeypatch.setenv("CI_RADAR_GITHUB_TOKEN", "test-token")
    monkeypatch.setattr(cli, "run_backfill", fail)

    result = runner.invoke(cli.app, ["backfill", "--repo", "example-org/shop"])

    assert result.exit_code == 1
    assert "backfill stopped: HTTP 404" in result.output
