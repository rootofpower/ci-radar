"""Background worker: a task queue on PostgreSQL (docs/adr/0007)."""

import logging
import threading
import time
from collections.abc import Callable, Mapping
from datetime import timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy import Engine, delete, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from ci_radar.classify.rules import RuleSet
from ci_radar.classify.service import CLASSIFY_JOB, classify_job_handler
from ci_radar.db.models import JobLog, Task, WebhookDelivery
from ci_radar.github.client import GitHubClient, RateLimitedError
from ci_radar.ingest.webhook import PROCESS_DELIVERY, process_delivery
from ci_radar.redact import redact_text

logger = logging.getLogger(__name__)

Handler = Callable[[Session, dict[str, Any]], None]


def build_handlers(client: GitHubClient | None, ruleset: RuleSet) -> dict[str, Handler]:
    return {
        PROCESS_DELIVERY: process_delivery,
        CLASSIFY_JOB: classify_job_handler(client, ruleset),
    }


MAX_ATTEMPTS = 5
PURGE_INTERVAL_SECONDS = 3600


def run_one(engine: Engine, handlers: Mapping[str, Handler]) -> bool:
    """Process one due task. Return False when there is nothing to do.

    The row stays locked while the task runs. `SKIP LOCKED` lets other workers take the
    next task instead of waiting, and if this process dies, PostgreSQL drops the lock
    and the task becomes available again.
    """
    with Session(engine) as session, session.begin():
        task = session.scalar(
            select(Task)
            .where(Task.status == "pending", Task.run_after <= func.now())
            .order_by(Task.run_after, Task.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if task is None:
            return False
        task.attempts += 1
        try:
            # A savepoint: a failed handler loses its own writes but keeps our task row.
            with session.begin_nested():
                handlers[task.kind](session, task.payload)
        except Exception as error:
            _record_failure(task, error)
        else:
            task.status = "done"
            task.last_error = None
            task.finished_at = func.now()
        return True


def _record_failure(task: Task, error: Exception) -> None:
    if isinstance(error, RateLimitedError):
        # Not the task's fault, so it does not use up an attempt.
        task.attempts -= 1
        task.run_after = func.now() + timedelta(seconds=error.retry_in)
        logger.warning("task %d (%s) postponed: %s", task.id, task.kind, error)
        return
    if isinstance(error, ValidationError):
        # Pydantic's message quotes the input, so keep only which fields were wrong.
        fields = ", ".join(".".join(map(str, item["loc"])) for item in error.errors())
        message = f"ValidationError: {fields}"
    else:
        message = redact_text(f"{type(error).__name__}: {error}")[:500]
    task.last_error = message
    # The same bad payload fails the same way every time, so do not retry it.
    if isinstance(error, ValidationError) or task.attempts >= MAX_ATTEMPTS:
        task.status = "failed"
        task.finished_at = func.now()
        logger.error("task %d (%s) failed for good: %s", task.id, task.kind, message)
    else:
        task.run_after = func.now() + timedelta(seconds=10 * 2**task.attempts)
        logger.warning("task %d (%s) will be retried: %s", task.id, task.kind, message)


def purge(engine: Engine, retention_days: int) -> int:
    """Delete finished tasks, payloads and log excerpts older than the retention period."""
    cutoff = func.now() - timedelta(days=retention_days)
    with Session(engine) as session, session.begin():
        session.execute(delete(Task).where(Task.finished_at < cutoff))
        session.execute(delete(JobLog).where(JobLog.fetched_at < cutoff))
        deleted = session.scalars(
            delete(WebhookDelivery)
            .where(WebhookDelivery.received_at < cutoff)
            .returning(WebhookDelivery.id)
        ).all()
    return len(deleted)


def run_forever(
    engine: Engine,
    handlers: Mapping[str, Handler],
    stop: threading.Event,
    *,
    retention_days: int,
    poll_seconds: float,
) -> None:
    """Process tasks until `stop` is set. The current task is always finished first."""
    next_purge = time.monotonic()
    while not stop.is_set():
        try:
            if time.monotonic() >= next_purge:
                logger.info("purged %d old webhook payloads", purge(engine, retention_days))
                next_purge = time.monotonic() + PURGE_INTERVAL_SECONDS
            busy = run_one(engine, handlers)
        except OperationalError:
            logger.warning("database unavailable, retrying")
            stop.wait(5)
            continue
        if not busy:
            stop.wait(poll_seconds)
