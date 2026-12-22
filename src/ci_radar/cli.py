"""Command-line interface.

Later milestones add `flaky` and `dora`.
"""

import logging
import signal
import threading
from contextlib import AbstractContextManager, nullcontext
from datetime import UTC, datetime, timedelta
from typing import Annotated

import typer
import uvicorn
from pydantic import ValidationError
from pydantic_settings import BaseSettings
from sqlalchemy import select
from sqlalchemy.orm import Session

from ci_radar import __version__, worker
from ci_radar.api.app import create_app
from ci_radar.classify.rules import load_rules
from ci_radar.classify.service import queue_outdated
from ci_radar.config import (
    BackfillSettings,
    DatabaseSettings,
    RulesSettings,
    ServerSettings,
    WorkerSettings,
)
from ci_radar.db.engine import open_engine
from ci_radar.db.migrate import upgrade
from ci_radar.db.models import Classification
from ci_radar.github.client import GitHubClient, GitHubError
from ci_radar.ingest.backfill import backfill as run_backfill

app = typer.Typer(
    name="ci-radar",
    help="CI reliability radar for GitHub Actions.",
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_show_locals=False,  # local variables can hold secrets
)


def _load[S: BaseSettings](settings: type[S]) -> S:
    """Read settings, or exit with the names of the variables that are wrong."""
    try:
        return settings()
    except ValidationError as error:
        for item in error.errors():  # never print the value: it may be a secret
            name = "CI_RADAR_" + "_".join(map(str, item["loc"])).upper()
            typer.echo(f"{name}: {item['msg']}", err=True)
        raise typer.Exit(2) from None


def _print_version(value: bool) -> None:
    if value:
        typer.echo(f"ci-radar {__version__}")
        raise typer.Exit


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=_print_version,
            is_eager=True,
            help="Show the version and exit.",
        ),
    ] = False,
) -> None:
    """CI reliability radar for GitHub Actions."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    # These log every request or migration step at INFO, which drowns our own messages.
    for noisy in ("httpx2", "httpcore2", "alembic"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


@app.command()
def serve(
    host: Annotated[str, typer.Option(help="Interface to bind to.")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Port to listen on.")] = 8000,
) -> None:
    """Run the HTTP API (webhook receiver, JSON API and /metrics)."""
    uvicorn.run(
        create_app(_load(ServerSettings)),
        host=host,
        port=port,
        server_header=False,  # do not advertise the server software
        log_level="info",
    )


@app.command()
def migrate() -> None:
    """Create or upgrade the database schema."""
    with open_engine(_load(DatabaseSettings).database_url) as engine:
        upgrade(engine)
    typer.echo("database schema is up to date")


@app.command("worker")
def run_worker() -> None:
    """Process queued background tasks until stopped."""
    settings = _load(WorkerSettings)
    stop = threading.Event()
    # Docker and Kubernetes stop a container with SIGTERM: finish the task, then exit.
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: stop.set())
    ruleset = load_rules(settings.rules_dir)
    log = logging.getLogger("ci_radar.worker")
    log.info("loaded %d rules, version %s", len(ruleset.rules), ruleset.version)
    token = settings.github_token
    if token is None or not token.get_secret_value():
        log.warning("CI_RADAR_GITHUB_TOKEN is not set: failures are classified without logs")
        github: AbstractContextManager[GitHubClient | None] = nullcontext()
    else:
        # Tasks run inside a transaction, so long waits go back to the queue instead.
        github = GitHubClient(token, settings.github_api_url, max_sleep=10)
    with open_engine(settings.database_url) as engine, github as client:
        worker.run_forever(
            engine,
            worker.build_handlers(client, ruleset),
            stop,
            retention_days=settings.payload_retention_days,
            poll_seconds=settings.worker_poll_seconds,
        )


@app.command()
def backfill(
    repo: Annotated[str, typer.Option(help="Repository as OWNER/NAME.")],
    days: Annotated[int, typer.Option(min=1, help="How many days back to load.")] = 30,
) -> None:
    """Load past runs, attempts, jobs and steps from the GitHub API."""
    settings = _load(BackfillSettings)
    until = datetime.now(UTC)
    with (
        open_engine(settings.database_url) as engine,
        GitHubClient(settings.github_token, settings.github_api_url) as client,
    ):
        try:
            result = run_backfill(engine, client, repo, until - timedelta(days=days), until)
        except GitHubError as error:
            typer.echo(f"backfill stopped: {error}", err=True)
            raise typer.Exit(1) from None
        typer.echo(
            f"{repo}: {result.runs} runs, {result.attempts} attempts, {result.jobs} jobs saved; "
            f"{result.skipped} attempts skipped; "
            f"API requests left this hour: {client.rate_limit_remaining}"
        )


@app.command("classify")
def run_classify() -> None:
    """Queue every failed job that the current rules have not classified yet."""
    settings = _load(RulesSettings)
    version = load_rules(settings.rules_dir).version
    with open_engine(settings.database_url) as engine, Session(engine) as session, session.begin():
        count = queue_outdated(session, version)
    typer.echo(f"{count} jobs queued for rule set {version}; the worker classifies them")


@app.command()
def explain(job_id: Annotated[int, typer.Argument(help="GitHub job ID.")]) -> None:
    """Show how a job was classified, and why. The newest answer comes last."""
    with open_engine(_load(DatabaseSettings).database_url) as engine, Session(engine) as session:
        rows = session.scalars(
            select(Classification)
            .where(Classification.job_id == job_id)
            .order_by(Classification.id)
        ).all()
        if not rows:
            typer.echo(f"job {job_id} has no classification", err=True)
            raise typer.Exit(1)
        for row in rows:
            typer.echo(
                f"{row.classified_at:%Y-%m-%d %H:%M} {row.failure_class} "
                f"by {row.rule_id or 'no rule'}@{row.ruleset_version}"
            )
            for line in row.evidence:
                where = f"line {line['number']}" if line["number"] else "annotation"
                typer.echo(f"  {where}: {line['text']}")
