"""The webhook endpoint, and the fixtures replayed through API and worker."""

import json
import random
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from ci_radar.api import webhook as webhook_module
from ci_radar.db.models import Job, Repository, RunAttempt, Step, Task, WebhookDelivery, WorkflowRun
from ci_radar.ingest.signature import sign
from ci_radar.worker import Handler, run_one
from tests.conftest import SECRET

pytestmark = pytest.mark.db


def post(client: TestClient, fixture: dict[str, Any], **headers: str) -> Any:
    body = json.dumps(fixture["payload"]).encode()
    return client.post(
        "/webhook",
        content=body,
        headers={
            "X-GitHub-Event": fixture["event"],
            "X-GitHub-Delivery": fixture["delivery"],
            "X-Hub-Signature-256": sign(SECRET, body),
            **headers,
        },
    )


def count(engine: Engine, model: type) -> int:
    with Session(engine) as session:
        return session.scalar(select(func.count()).select_from(model)) or 0


def drain(engine: Engine, handlers: dict[str, Handler]) -> None:
    while run_one(engine, handlers):
        pass


def snapshot(engine: Engine) -> dict[str, list[tuple[Any, ...]]]:
    with Session(engine) as session:
        return {
            model.__tablename__: sorted(
                (tuple(row) for row in session.execute(select(*model.__table__.columns))), key=str
            )
            for model in (Repository, WorkflowRun, RunAttempt, Job, Step)
        }


def test_replaying_the_fixtures_produces_the_expected_rows(
    client: TestClient,
    engine: Engine,
    handlers: dict[str, Handler],
    webhook_fixtures: list[dict[str, Any]],
):
    for fixture in webhook_fixtures:
        response = post(client, fixture)
        assert (response.status_code, response.json()) == (202, {"status": "accepted"})
    drain(engine, handlers)

    with Session(engine) as session:
        repository = session.scalars(select(Repository)).one()
        assert (repository.id, repository.full_name) == (1001, "example-org/shop")

        attempts = session.scalars(
            select(RunAttempt).order_by(RunAttempt.run_id, RunAttempt.attempt)
        )
        assert [(a.run_id, a.attempt, a.status, a.conclusion) for a in attempts] == [
            (5001, 1, "completed", "failure"),
            (5001, 2, "completed", "success"),
            (5002, 1, "queued", None),  # its run event never arrived
        ]

        jobs = session.scalars(select(Job).order_by(Job.id))
        assert [(j.id, j.attempt, j.name, j.conclusion) for j in jobs] == [
            (9001, 1, "unit tests", "failure"),
            (9002, 1, "lint", "success"),  # the late `in_progress` event did not win
            (9003, 2, "unit tests", "success"),
            (9004, 1, "build docs", "success"),
        ]

        failed = session.scalars(select(Step).where(Step.conclusion == "failure")).one()
        assert (failed.job_id, failed.number, failed.name) == (9001, 3, "Run tests")

        run = session.get_one(WorkflowRun, 5001)
        assert (run.workflow_name, run.run_number, run.event) == ("CI", 17, "push")
        assert session.scalars(select(Task.status).distinct()).all() == ["done"]
    assert count(engine, Step) == 8


@pytest.mark.parametrize("seed", range(5))
def test_the_order_of_events_does_not_matter(
    client: TestClient,
    engine: Engine,
    handlers: dict[str, Handler],
    webhook_fixtures: list[dict[str, Any]],
    seed: int,
):
    for fixture in webhook_fixtures:
        post(client, fixture)
    drain(engine, handlers)
    expected = snapshot(engine)

    shuffled = random.Random(seed).sample(webhook_fixtures, len(webhook_fixtures))  # noqa: S311
    with engine.begin() as connection:
        for model in (Repository, Task, WebhookDelivery):
            connection.execute(model.__table__.delete())  # type: ignore[attr-defined]
    for fixture in shuffled:
        post(client, fixture)
    drain(engine, handlers)

    assert snapshot(engine) == expected


@pytest.mark.parametrize("signature", ["sha256=" + "0" * 64, "", "é", None])
def test_an_invalid_signature_is_rejected(
    client: TestClient,
    engine: Engine,
    webhook_fixtures: list[dict[str, Any]],
    signature: str | None,
):
    fixture = webhook_fixtures[0]
    headers = {"X-GitHub-Event": fixture["event"], "X-GitHub-Delivery": fixture["delivery"]}
    if signature is not None:
        headers["X-Hub-Signature-256"] = signature

    response = client.post(
        "/webhook",
        content=json.dumps(fixture["payload"]).encode(),
        headers={name: value.encode() for name, value in headers.items()},
    )

    assert response.status_code == 401
    assert count(engine, WebhookDelivery) == 0


def test_a_duplicate_delivery_is_ignored(
    client: TestClient, engine: Engine, webhook_fixtures: list[dict[str, Any]]
):
    post(client, webhook_fixtures[0])

    response = post(client, webhook_fixtures[0])

    assert response.json() == {"status": "duplicate"}
    assert count(engine, WebhookDelivery) == 1
    assert count(engine, Task) == 1


def test_emails_are_redacted_before_storage(
    client: TestClient, engine: Engine, webhook_fixtures: list[dict[str, Any]]
):
    assert "dev@example.com" in json.dumps(webhook_fixtures[0]["payload"])

    post(client, webhook_fixtures[0])

    with Session(engine) as session:
        stored = json.dumps(session.scalars(select(WebhookDelivery.payload)).one())
    assert "dev@example.com" not in stored
    assert "[REDACTED]" in stored


def test_other_events_are_ignored(client: TestClient, engine: Engine):
    fixture = {"event": "ping", "delivery": str(uuid.uuid4()), "payload": {"zen": "ok"}}

    assert post(client, fixture).json() == {"status": "ignored"}
    assert count(engine, WebhookDelivery) == 0


def test_a_bad_delivery_id_is_rejected(client: TestClient, webhook_fixtures: list[dict[str, Any]]):
    response = post(client, webhook_fixtures[0], **{"X-GitHub-Delivery": "not-a-uuid"})

    assert response.status_code == 400


@pytest.mark.parametrize("body", [b"not json", b"[]", b"\xff"])
def test_a_signed_body_that_is_not_a_json_object_is_rejected(client: TestClient, body: bytes):
    response = client.post(
        "/webhook",
        content=body,
        headers={
            "X-GitHub-Event": "workflow_run",
            "X-GitHub-Delivery": str(uuid.uuid4()),
            "X-Hub-Signature-256": sign(SECRET, body),
        },
    )

    assert response.status_code == 400


def test_a_large_body_is_rejected(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(webhook_module, "MAX_BODY_BYTES", 10)

    assert client.post("/webhook", content=b"x" * 11).status_code == 413
