"""Idempotent writes of repositories, runs, attempts, jobs and steps.

Webhooks can arrive twice, out of order or not at all, and the backfill may write the
same rows at the same time. Every function here is an upsert, and an older status never
overwrites a newer one. Rows are always locked in the same order (repository, run,
attempt, job), so concurrent writers cannot deadlock.
"""

from typing import Any

from sqlalchemy import ColumnElement, case, delete, insert
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from ci_radar.db.models import Job, Repository, RunAttempt, Step, WorkflowRun
from ci_radar.github.payloads import JobPayload, RepositoryPayload, RunPayload


def save_run(session: Session, repository: RepositoryPayload, run: RunPayload) -> None:
    """Save a run and the attempt it describes."""
    _save_repository(session, repository)
    values = {
        "repository_id": repository.id,
        "head_sha": run.head_sha,
        "head_branch": run.head_branch,
        "workflow_name": run.name,
        "workflow_id": run.workflow_id,
        "run_number": run.run_number,
        "event": run.event,
        "created_at": run.created_at,
    }
    session.execute(
        pg_insert(WorkflowRun)
        .values(id=run.id, **values)
        .on_conflict_do_update(index_elements=[WorkflowRun.id], set_=values)
    )
    attempt = {
        "status": run.status,
        "conclusion": run.conclusion,
        "started_at": run.run_started_at,
        "updated_at": run.updated_at,
    }
    statement = pg_insert(RunAttempt).values(run_id=run.id, attempt=run.run_attempt, **attempt)
    session.execute(
        statement.on_conflict_do_update(
            index_elements=[RunAttempt.run_id, RunAttempt.attempt],
            set_=attempt,
            where=_progress(statement.excluded.status) >= _progress(RunAttempt.status),
        )
    )


def save_job(session: Session, repository: RepositoryPayload, job: JobPayload) -> None:
    """Save a job and its steps, creating placeholder parents if they are missing."""
    _save_repository(session, repository)
    session.execute(
        pg_insert(WorkflowRun)
        .values(
            id=job.run_id,
            repository_id=repository.id,
            head_sha=job.head_sha,
            head_branch=job.head_branch,
            workflow_name=job.workflow_name,
        )
        .on_conflict_do_nothing()
    )
    session.execute(
        pg_insert(RunAttempt)
        .values(run_id=job.run_id, attempt=job.run_attempt, status="queued")
        .on_conflict_do_nothing()
    )
    values: dict[str, Any] = {
        "run_id": job.run_id,
        "attempt": job.run_attempt,
        "name": job.name,
        "status": job.status,
        "conclusion": job.conclusion,
        "created_at": job.created_at,
        "started_at": job.started_at,
        "completed_at": job.completed_at,
        "runner_name": job.runner_name,
        "runner_group_name": job.runner_group_name,
        "labels": job.labels,
        "carried_over": job.carried_over,
    }
    statement = pg_insert(Job).values(id=job.id, **values)
    written = session.scalar(
        statement.on_conflict_do_update(
            index_elements=[Job.id],
            set_=values,
            where=_progress(statement.excluded.status) >= _progress(Job.status),
        ).returning(Job.id)
    )
    if written is None:
        return  # a late event: the stored job is already further along
    session.execute(delete(Step).where(Step.job_id == job.id))
    if job.steps:
        session.execute(
            insert(Step), [{"job_id": job.id, **step.model_dump()} for step in job.steps]
        )


def _save_repository(session: Session, repository: RepositoryPayload) -> None:
    values = repository.model_dump(exclude={"id"})
    session.execute(
        pg_insert(Repository)
        .values(id=repository.id, **values)
        .on_conflict_do_update(index_elements=[Repository.id], set_=values)
    )


def _progress(status: ColumnElement[str] | Any) -> ColumnElement[int]:
    """Order statuses: anything waiting (0) < in_progress (1) < completed (2)."""
    return case((status == "completed", 2), (status == "in_progress", 1), else_=0)
