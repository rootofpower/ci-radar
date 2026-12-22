"""Load past runs through the REST API. Also closes gaps left by lost webhooks."""

import logging
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from ci_radar.classify.service import queue_classification
from ci_radar.github.client import GitHubClient, GitHubError
from ci_radar.github.payloads import RepositoryPayload, RunPayload
from ci_radar.ingest.store import save_job, save_run

logger = logging.getLogger(__name__)


@dataclass
class BackfillResult:
    runs: int = 0
    attempts: int = 0
    jobs: int = 0
    skipped: int = 0


def backfill(
    engine: Engine, client: GitHubClient, full_name: str, since: datetime, until: datetime
) -> BackfillResult:
    """Save every run created in [since, until], with all its attempts, jobs and steps.

    Each attempt is committed on its own, so an interrupted backfill keeps its progress
    and can simply be started again.
    """
    repository = client.repository(full_name)
    result = BackfillResult()
    for run in client.runs(full_name, since, until):
        result.runs += 1
        for number in range(1, run.run_attempt + 1):
            try:
                _save_attempt(engine, client, repository, run, number, result)
            except GitHubError as error:
                if error.status != 404:
                    raise
                # Deleted between listing and reading. One gap must not stop the rest.
                result.skipped += 1
                logger.warning("run %d attempt %d is gone, skipping", run.id, number)
    return result


def _save_attempt(
    engine: Engine,
    client: GitHubClient,
    repository: RepositoryPayload,
    run: RunPayload,
    number: int,
    result: BackfillResult,
) -> None:
    # The list already describes the latest attempt; only older ones need a request.
    is_latest = number == run.run_attempt
    attempt = run if is_latest else client.run_attempt(repository.full_name, run.id, number)
    # All requests happen before the transaction, so it never waits for the network.
    jobs = list(client.jobs(repository.full_name, run.id, number))
    with Session(engine) as session, session.begin():
        save_run(session, repository, attempt)
        for job in jobs:
            save_job(session, repository, job)
            queue_classification(session, job.id)
    result.attempts += 1
    result.jobs += len(jobs)
