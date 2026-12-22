import threading
from typing import Any

import pytest
from sqlalchemy import Engine, func, select, text, update
from sqlalchemy.orm import Session

from ci_radar import worker
from ci_radar.db.models import Repository, Task, WebhookDelivery
from ci_radar.github.client import RateLimitedError
from ci_radar.ingest.webhook import PROCESS_DELIVERY

pytestmark = pytest.mark.db


def add_task(engine: Engine, kind: str = "test", **payload: Any) -> None:
    with Session(engine) as session, session.begin():
        session.add(Task(kind=kind, payload=payload))


def get_task(engine: Engine) -> Task:
    with Session(engine) as session:
        return session.scalars(select(Task)).one()


def broken(session: Session, payload: dict[str, Any]) -> None:
    session.add(Repository(id=1, full_name="half/done", private=False))
    session.flush()
    raise RuntimeError("password=hunter2")


def test_a_failed_task_is_rolled_back_and_retried_later(engine: Engine):
    add_task(engine)

    assert worker.run_one(engine, {"test": broken})

    task = get_task(engine)
    assert (task.status, task.attempts) == ("pending", 1)
    assert task.last_error == "RuntimeError: password=[REDACTED]"
    assert not worker.run_one(engine, {"test": broken})  # not due yet
    with Session(engine) as session:
        assert session.scalars(select(Repository)).all() == []


def test_a_task_fails_for_good_after_the_last_attempt(engine: Engine):
    add_task(engine)
    for _ in range(worker.MAX_ATTEMPTS):
        with engine.begin() as connection:
            connection.execute(update(Task).values(run_after=func.now()))
        assert worker.run_one(engine, {"test": broken})

    task = get_task(engine)
    assert (task.status, task.attempts) == ("failed", worker.MAX_ATTEMPTS)
    assert task.finished_at is not None


def test_a_rate_limit_postpones_the_task_without_using_an_attempt(engine: Engine):
    def limited(session: Session, payload: dict[str, Any]) -> None:
        raise RateLimitedError(600)

    add_task(engine)

    worker.run_one(engine, {"test": limited})

    task = get_task(engine)
    assert (task.status, task.attempts) == ("pending", 0)
    assert (task.run_after - task.created_at).total_seconds() == pytest.approx(600, abs=5)


def test_a_malformed_payload_is_not_retried(engine: Engine, handlers: dict[str, worker.Handler]):
    delivery_id = "00000000-0000-0000-0000-000000000001"
    with Session(engine) as session, session.begin():
        session.add(
            WebhookDelivery(id=delivery_id, event="workflow_run", payload={"workflow_run": {}})
        )
    add_task(engine, PROCESS_DELIVERY, delivery_id=delivery_id)

    worker.run_one(engine, handlers)

    task = get_task(engine)
    assert (task.status, task.attempts) == ("failed", 1)
    assert "repository" in (task.last_error or "")


def test_two_workers_never_take_the_same_task(engine: Engine):
    add_task(engine)
    others: list[bool] = []

    def handler(session: Session, payload: dict[str, Any]) -> None:
        # A second worker looks for work while the first one is still busy.
        others.append(worker.run_one(engine, {"test": handler}))

    assert worker.run_one(engine, {"test": handler})
    assert others == [False]


def test_purge_deletes_only_old_payloads(engine: Engine):
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO webhook_deliveries (id, event, payload, received_at) VALUES"
                " (gen_random_uuid(), 'old', '{}', now() - interval '15 days'),"
                " (gen_random_uuid(), 'new', '{}', now() - interval '13 days')"
            )
        )

    assert worker.purge(engine, retention_days=14) == 1
    with Session(engine) as session:
        assert session.scalars(select(WebhookDelivery.event)).all() == ["new"]


def test_run_forever_works_until_stopped(engine: Engine, monkeypatch: pytest.MonkeyPatch):
    stop = threading.Event()
    results = [True, False]

    def fake_run_one(engine: Engine, handlers: object) -> bool:
        if len(results) == 1:
            stop.set()
        return results.pop(0)

    monkeypatch.setattr(worker, "run_one", fake_run_one)

    worker.run_forever(engine, {}, stop, retention_days=14, poll_seconds=0.01)

    assert results == []
