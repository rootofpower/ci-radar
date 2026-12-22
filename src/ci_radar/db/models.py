"""Database tables. See docs/adr/0006-attempts-data-model.md.

GitHub's own IDs are primary keys where they exist, which makes every write an
idempotent upsert: the same event or API response can be applied any number of times.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    MetaData,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    # Predictable constraint names, so later migrations can refer to them.
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "fk": "fk_%(table_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {  # noqa: RUF012 - SQLAlchemy reads this class attribute
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB,
        list[str]: JSONB,
        list[dict[str, Any]]: JSONB,
    }


class Repository(Base):
    __tablename__ = "repositories"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    full_name: Mapped[str] = mapped_column(index=True)  # can change: repositories get renamed
    default_branch: Mapped[str | None]
    private: Mapped[bool]


class WorkflowRun(Base):
    """One run of a workflow for one commit. A re-run adds an attempt, not a run."""

    __tablename__ = "workflow_runs"
    __table_args__ = (Index(None, "repository_id", "workflow_name", "head_sha"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    repository_id: Mapped[int] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"))
    head_sha: Mapped[str]
    head_branch: Mapped[str | None]
    workflow_name: Mapped[str | None]
    # A job event can arrive before the run event. It does not carry these fields,
    # so they stay NULL until the run event or the backfill fills them in.
    workflow_id: Mapped[int | None] = mapped_column(BigInteger)
    run_number: Mapped[int | None]
    event: Mapped[str | None]
    created_at: Mapped[datetime | None] = mapped_column(index=True)


class RunAttempt(Base):
    __tablename__ = "run_attempts"

    run_id: Mapped[int] = mapped_column(
        ForeignKey("workflow_runs.id", ondelete="CASCADE"), primary_key=True
    )
    attempt: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    status: Mapped[str]
    conclusion: Mapped[str | None]
    started_at: Mapped[datetime | None]
    updated_at: Mapped[datetime | None]


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["run_id", "attempt"],
            ["run_attempts.run_id", "run_attempts.attempt"],
            ondelete="CASCADE",
        ),
        Index(None, "run_id", "attempt"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    run_id: Mapped[int] = mapped_column(BigInteger)
    attempt: Mapped[int]
    name: Mapped[str]
    status: Mapped[str]
    conclusion: Mapped[str | None]
    created_at: Mapped[datetime | None]
    started_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    runner_name: Mapped[str | None]
    runner_group_name: Mapped[str | None]
    labels: Mapped[list[str]]
    # True when GitHub copied this job from an earlier attempt instead of running it.
    carried_over: Mapped[bool]
    # True when a later attempt of this failed job passed, whatever its class is.
    rerun_recovered: Mapped[bool] = mapped_column(server_default="false")


class Step(Base):
    __tablename__ = "steps"

    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True)
    number: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    name: Mapped[str]
    status: Mapped[str]
    conclusion: Mapped[str | None]
    started_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]


class JobLog(Base):
    """The redacted excerpt of a job log, kept for a limited time (docs/adr/0011)."""

    __tablename__ = "job_logs"

    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True)
    excerpt: Mapped[list[dict[str, Any]]]
    fetched_at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)


class Classification(Base):
    """One answer to "why did this job fail?". Append-only: the newest row is current."""

    __tablename__ = "classifications"
    __table_args__ = (Index(None, "job_id", "id"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    failure_class: Mapped[str]
    rule_id: Mapped[str | None]
    ruleset_version: Mapped[str]
    evidence: Mapped[list[dict[str, Any]]]
    classified_at: Mapped[datetime] = mapped_column(server_default=func.now())


class WebhookDelivery(Base):
    """A redacted webhook payload, kept for a limited time (docs/adr/0008)."""

    __tablename__ = "webhook_deliveries"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)  # X-GitHub-Delivery
    event: Mapped[str]
    payload: Mapped[dict[str, Any]]
    received_at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)


class Task(Base):
    """A unit of background work (docs/adr/0007)."""

    __tablename__ = "tasks"
    __table_args__ = (
        # Small partial index: the worker only ever looks for pending tasks.
        Index("ix_tasks_pending", "run_after", "id", postgresql_where=text("status = 'pending'")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    kind: Mapped[str]
    payload: Mapped[dict[str, Any]]
    status: Mapped[str] = mapped_column(server_default="pending")  # pending, done, failed
    attempts: Mapped[int] = mapped_column(server_default="0")
    run_after: Mapped[datetime] = mapped_column(server_default=func.now())
    last_error: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]
