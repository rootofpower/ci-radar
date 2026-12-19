import runpy
from importlib.metadata import version
from typing import Any

import pytest
import uvicorn
from fastapi import FastAPI
from typer.testing import CliRunner

from ci_radar import cli

runner = CliRunner()


def test_version_flag_prints_installed_package_version():
    result = runner.invoke(cli.app, ["--version"])

    assert result.exit_code == 0
    assert result.stdout.strip() == f"ci-radar {version('ci-radar')}"


def test_no_arguments_shows_help():
    result = runner.invoke(cli.app, [])

    # Click exits with code 2 when it prints help because a command is missing.
    assert result.exit_code == 2
    assert "serve" in result.output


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
