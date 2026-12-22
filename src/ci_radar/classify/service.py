"""Classify stored jobs: collect the facts, apply the rules, keep the history."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import BigInteger, cast, exists, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from ci_radar.classify.engine import (
    FAILED_CONCLUSIONS,
    TIMEOUT_ANNOTATION,
    Failure,
    Rerun,
    classify,
    is_failure,
)
from ci_radar.classify.excerpt import Line, build_excerpt
from ci_radar.classify.rules import RuleSet
from ci_radar.db.models import Classification, Job, JobLog, Repository, Step, Task, WorkflowRun
from ci_radar.github.client import GitHubClient, GitHubError

logger = logging.getLogger(__name__)

CLASSIFY_JOB = "classify_job"
LOG_DELAY = timedelta(minutes=3)
_CANDIDATES = [*sorted(FAILED_CONCLUSIONS), "cancelled"]


def queue_classification(session: Session, job_id: int) -> None:
    """Queue the work that one stored job makes necessary.

    A failed job must be classified. A later attempt can also change the answer for the
    earlier failures of the same job (docs/adr/0003), so those are queued again.
    """
    job = session.get_one(Job, job_id)
    if job.status != "completed" or job.carried_over:
        return
    earlier = select(Job.id).where(
        Job.run_id == job.run_id, Job.name == job.name, Job.attempt < job.attempt
    )
    _queue(session, Job.id.in_(earlier) | (Job.id == job.id))


def queue_outdated(session: Session, ruleset_version: str) -> int:
    """Queue every failed job that the current rules have not classified yet."""
    current = exists().where(
        Classification.job_id == Job.id, Classification.ruleset_version == ruleset_version
    )
    return _queue(session, ~current)


def _queue(session: Session, condition: Any) -> int:
    pending = exists().where(
        Task.kind == CLASSIFY_JOB,
        Task.status == "pending",
        cast(Task.payload["job_id"].astext, BigInteger) == Job.id,
    )
    job_ids = session.scalars(
        select(Job.id).where(
            condition,
            Job.status == "completed",
            Job.conclusion.in_(_CANDIDATES),
            Job.carried_over.is_(False),
            ~pending,
        )
    ).all()
    session.add_all(Task(kind=CLASSIFY_JOB, payload={"job_id": job_id}) for job_id in job_ids)
    return len(job_ids)


def classify_job_handler(
    client: GitHubClient | None, ruleset: RuleSet
) -> Callable[[Session, dict[str, Any]], None]:
    """Build the task handler. Without a client, logs cannot be downloaded."""

    def handle(session: Session, payload: dict[str, Any]) -> None:
        job = session.get_one(Job, payload["job_id"])
        excerpt = _load_excerpt(session, client, job)
        previous = session.scalar(
            select(Classification)
            .where(Classification.job_id == job.id)
            .order_by(Classification.id.desc())
            .limit(1)
        )
        if excerpt is None:
            if previous is not None:
                return  # the log expired: keep the answer that was based on it
            excerpt = []
        if not is_failure(job.conclusion, excerpt):
            return  # cancelled by a person or by a newer run
        rerun = _rerun_result(session, job)
        job.rerun_recovered = rerun == "passed"
        result = classify(
            Failure(
                conclusion=job.conclusion or "",
                failed_steps=list(
                    session.scalars(
                        select(Step.name)
                        .where(
                            Step.job_id == job.id,
                            or_(
                                Step.conclusion.in_(FAILED_CONCLUSIONS),
                                Step.conclusion == "cancelled",
                            ),
                        )
                        .order_by(Step.number)
                    )
                ),
                rerun=rerun,
                excerpt=excerpt,
            ),
            ruleset,
        )
        answer = (result.failure_class, result.rule_id, ruleset.version)
        if previous is None or answer != (
            previous.failure_class,
            previous.rule_id,
            previous.ruleset_version,
        ):
            session.add(
                Classification(
                    job_id=job.id,
                    failure_class=result.failure_class,
                    rule_id=result.rule_id,
                    ruleset_version=ruleset.version,
                    evidence=[line.model_dump() for line in result.evidence],
                )
            )

    return handle


def _rerun_result(session: Session, job: Job) -> Rerun:
    """Compare a failed job with the other attempts of the same job in the same run."""
    others = session.execute(
        select(Job.attempt, Job.conclusion).where(
            Job.run_id == job.run_id,
            Job.name == job.name,
            Job.attempt != job.attempt,
            Job.carried_over.is_(False),
            Job.status == "completed",
        )
    ).all()
    if any(attempt > job.attempt and conclusion == "success" for attempt, conclusion in others):
        return "passed"
    # An earlier failure counts too: the last attempt also "failed again".
    if any(conclusion in FAILED_CONCLUSIONS for _, conclusion in others):
        return "failed"
    return "none"


def _load_excerpt(session: Session, client: GitHubClient | None, job: Job) -> list[Line] | None:
    """Return the stored excerpt, or download it. None if the log is not available."""
    stored = session.get(JobLog, job.id)
    if stored is not None:
        return [Line.model_validate(line) for line in stored.excerpt]
    if client is None:
        return None
    full_name = session.scalars(
        select(Repository.full_name)
        .join(WorkflowRun, WorkflowRun.repository_id == Repository.id)
        .where(WorkflowRun.id == job.run_id)
    ).one()
    # GitHub publishes the log a little later than the event, so early on a missing log
    # means "not yet". The task queue retries for longer than this grace period.
    is_recent = job.completed_at is not None and datetime.now(UTC) - job.completed_at < LOG_DELAY
    excerpt = download_excerpt(
        client,
        full_name,
        job.id,
        with_log=job.conclusion != "cancelled",
        log_required=is_recent,
    )
    if excerpt is None:
        return None
    # Another worker may have stored the same log a moment ago.
    session.execute(
        pg_insert(JobLog)
        .values(job_id=job.id, excerpt=[line.model_dump() for line in excerpt])
        .on_conflict_do_nothing()
    )
    return excerpt


def download_excerpt(
    client: GitHubClient,
    full_name: str,
    job_id: int,
    *,
    with_log: bool = True,
    log_required: bool = False,
) -> list[Line] | None:
    """Fetch annotations and log. None if GitHub has neither.

    With `log_required`, a missing log is an error, so that the caller tries again.
    """
    try:
        annotations = client.annotations(full_name, job_id)
    except GitHubError as error:
        if error.status != 404:
            raise
        annotations = []
    # Most cancelled jobs are not failures; only the annotations can tell.
    if not with_log and not any(TIMEOUT_ANNOTATION in text for text in annotations):
        return build_excerpt([], annotations)
    try:
        with client.job_log(full_name, job_id) as log:
            return build_excerpt(log, annotations)
    except GitHubError as error:
        if error.status not in (404, 410) or log_required:
            raise
        logger.info("the log of job %d is not available", job_id)
        # A runner that died uploads no log, but its annotation says what happened.
        return build_excerpt([], annotations) if annotations else None
