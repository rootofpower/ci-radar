"""From stored jobs to stored classifications, with a fake GitHub."""

from datetime import UTC, datetime, timedelta

import httpx2
import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from ci_radar import cli
from ci_radar.classify.rules import FailureClass, Rule, RuleSet
from ci_radar.classify.service import queue_classification, queue_outdated
from ci_radar.db.models import (
    Classification,
    Job,
    JobLog,
    Repository,
    RunAttempt,
    Task,
    WorkflowRun,
)
from ci_radar.github.client import GitHubClient
from ci_radar.worker import build_handlers, run_one

pytestmark = pytest.mark.db

OLD = datetime(2026, 12, 1, tzinfo=UTC)
RULES = RuleSet(
    version="v1",
    rules=[
        Rule.model_validate(
            {
                "id": "assertion",
                "class": "regression",
                "match": {"log": "AssertionError"},
                "description": "test",
                "examples": ["AssertionError"],
            }
        ),
        Rule.model_validate(
            {
                "id": "timeout",
                "class": "system",
                "component": "agent",
                "match": {"log": "maximum execution time"},
                "description": "test",
                "examples": ["maximum execution time"],
            }
        ),
    ],
)


def add_job(
    engine: Engine, job_id: int, attempt: int, conclusion: str, completed_at: datetime = OLD
) -> None:
    with Session(engine) as session, session.begin():
        if session.get(Repository, 1) is None:
            session.add(Repository(id=1, full_name="example-org/shop", private=False))
            session.flush()
            session.add(WorkflowRun(id=1, repository_id=1, head_sha="abc"))
            session.flush()
        session.add(RunAttempt(run_id=1, attempt=attempt, status="completed"))
        session.flush()
        session.add(
            Job(
                id=job_id,
                run_id=1,
                attempt=attempt,
                name="tests",
                status="completed",
                conclusion=conclusion,
                completed_at=completed_at,
                labels=[],
                carried_over=False,
            )
        )
        session.flush()
        queue_classification(session, job_id)


def fake_github(
    log: str | None = "AssertionError: 1 != 2", annotations: tuple[str, ...] = ()
) -> GitHubClient:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.host == "logs.example":
            assert "authorization" not in request.headers  # our token stays with GitHub
            return httpx2.Response(200, text=log or "")
        if request.url.path.endswith("/annotations"):
            return httpx2.Response(200, json=[{"message": text} for text in annotations])
        if log is None:
            return httpx2.Response(404)
        return httpx2.Response(302, headers={"location": "https://logs.example/1"})

    return GitHubClient(SecretStr("test-token"), transport=httpx2.MockTransport(handler))


def drain(engine: Engine, client: GitHubClient | None, rules: RuleSet = RULES) -> None:
    while run_one(engine, build_handlers(client, rules)):
        pass


def answers(engine: Engine, job_id: int) -> list[tuple[str, str | None]]:
    with Session(engine) as session:
        rows = session.scalars(
            select(Classification)
            .where(Classification.job_id == job_id)
            .order_by(Classification.id)
        )
        return [(row.failure_class, row.rule_id) for row in rows]


def test_a_later_attempt_adds_a_new_answer_and_keeps_the_old_one(engine: Engine):
    add_job(engine, 1, 1, "failure")
    drain(engine, fake_github())
    assert answers(engine, 1) == [("regression", "assertion")]

    add_job(engine, 2, 2, "success")
    drain(engine, None)  # the excerpt is stored, so GitHub is not needed again

    assert answers(engine, 1) == [("regression", "assertion"), ("flaky", "rerun-passed")]
    assert answers(engine, 2) == []
    with Session(engine) as session:
        assert session.get_one(Job, 1).rerun_recovered is True


def test_a_job_with_a_real_id_is_queued_only_once(engine: Engine):
    job_id = 155_921_516_484  # GitHub's IDs do not fit into 32 bits

    add_job(engine, job_id, 1, "failure")
    with Session(engine) as session, session.begin():
        queue_classification(session, job_id)

    with Session(engine) as session:
        assert session.scalars(select(Task.payload)).all() == [{"job_id": job_id}]


def test_a_job_that_fails_again_is_a_regression_in_every_attempt(engine: Engine):
    add_job(engine, 1, 1, "failure")
    add_job(engine, 2, 2, "failure")

    drain(engine, fake_github(log="nothing useful"))

    assert answers(engine, 1) == answers(engine, 2) == [("regression", "rerun-failed-again")]


def test_an_unchanged_answer_is_not_stored_twice(engine: Engine):
    add_job(engine, 1, 1, "failure")
    drain(engine, fake_github())
    with Session(engine) as session, session.begin():
        queue_classification(session, 1)
    drain(engine, fake_github())

    assert len(answers(engine, 1)) == 1


def test_a_cancelled_job_counts_only_after_a_timeout(engine: Engine):
    add_job(engine, 1, 1, "cancelled")
    drain(engine, fake_github(annotations=("The operation was canceled.",)))
    assert answers(engine, 1) == []

    add_job(engine, 2, 2, "cancelled")
    drain(
        engine,
        fake_github(annotations=("The job has exceeded the maximum execution time of 1m0s",)),
    )
    assert answers(engine, 2) == [("system", "timeout")]


def test_a_missing_log_is_retried_while_the_job_is_recent(engine: Engine):
    add_job(engine, 1, 1, "failure", datetime.now(UTC) - timedelta(seconds=5))

    drain(engine, fake_github(log=None))

    assert answers(engine, 1) == []
    with Session(engine) as session:
        assert session.scalars(select(Task.status)).all() == ["pending"]


def test_an_expired_log_gives_unknown_but_never_replaces_an_answer(engine: Engine):
    add_job(engine, 1, 1, "failure")
    drain(engine, fake_github(log=None))
    assert answers(engine, 1) == [("unknown", None)]

    add_job(engine, 2, 2, "failure")
    drain(engine, fake_github())
    with Session(engine) as session, session.begin():
        session.delete(session.get_one(JobLog, 2))
        queue_classification(session, 2)
    drain(engine, fake_github(log=None))
    assert answers(engine, 2) == [("regression", "assertion")]


def test_new_rules_reclassify_old_jobs(engine: Engine):
    add_job(engine, 1, 1, "failure")
    drain(engine, fake_github())
    with Session(engine) as session, session.begin():
        assert queue_outdated(session, "v1") == 0
        assert queue_outdated(session, "v2") == 1
        assert queue_outdated(session, "v2") == 0  # already queued

    drain(engine, None, RuleSet(version="v2", rules=[]))

    assert answers(engine, 1)[-1] == (FailureClass.UNKNOWN, None)


def test_explain_shows_rule_version_and_evidence(
    engine: Engine, database_url: SecretStr, monkeypatch: pytest.MonkeyPatch
):
    add_job(engine, 1, 1, "failure")
    drain(engine, fake_github())
    monkeypatch.setenv("CI_RADAR_DATABASE_URL", database_url.get_secret_value())

    result = CliRunner().invoke(cli.app, ["explain", "1"])

    assert "regression by assertion@v1" in result.output
    assert "line 1: AssertionError: 1 != 2" in result.output
    assert CliRunner().invoke(cli.app, ["explain", "404"]).exit_code == 1
