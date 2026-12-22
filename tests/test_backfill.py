"""Backfill against a fake GitHub API and a real database."""

from datetime import UTC, datetime
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from ci_radar.db.models import Job, RunAttempt
from ci_radar.github.client import GitHubClient, GitHubError
from ci_radar.ingest.backfill import BackfillResult, backfill

pytestmark = pytest.mark.db

SINCE, UNTIL = datetime(2026, 12, 1, tzinfo=UTC), datetime(2026, 12, 2, tzinfo=UTC)
BASE = "/repos/example-org/shop"


def run(run_id: int, attempt: int, conclusion: str) -> dict[str, Any]:
    return {
        "id": run_id,
        "name": "CI",
        "workflow_id": 301,
        "run_number": 17,
        "run_attempt": attempt,
        "event": "push",
        "head_sha": "abc",
        "head_branch": "main",
        "status": "completed",
        "conclusion": conclusion,
        "created_at": "2026-12-01T10:00:00Z",
        "run_started_at": "2026-12-01T10:00:00Z",
        "updated_at": "2026-12-01T10:03:00Z",
    }


def job(
    job_id: int, attempt: int, name: str, conclusion: str, created: str, completed: str
) -> dict[str, Any]:
    return {
        "id": job_id,
        "run_id": 5001,
        "run_attempt": attempt,
        "workflow_name": "CI",
        "head_sha": "abc",
        "name": name,
        "status": "completed",
        "conclusion": conclusion,
        "created_at": f"2026-12-01T{created}Z",
        "started_at": f"2026-12-01T{created}Z",
        "completed_at": f"2026-12-01T{completed}Z",
    }


# Same shape as a real "Re-run failed jobs": attempt 2 lists `lint` with a new ID
# and `created_at`, although only `tests` ran again.
RESPONSES: dict[str, Any] = {
    BASE: {"id": 1001, "full_name": "example-org/shop", "default_branch": "main", "private": False},
    f"{BASE}/actions/runs": {"total_count": 1, "workflow_runs": [run(5001, 2, "success")]},
    f"{BASE}/actions/runs/5001/attempts/1": run(5001, 1, "failure"),
    f"{BASE}/actions/runs/5001/attempts/1/jobs": {
        "jobs": [
            job(1, 1, "lint", "success", "10:00:00", "10:01:00"),
            job(2, 1, "tests", "failure", "10:00:00", "10:02:00"),
        ]
    },
    f"{BASE}/actions/runs/5001/attempts/2/jobs": {
        "jobs": [
            job(3, 2, "lint", "success", "10:05:00", "10:01:00"),
            job(4, 2, "tests", "success", "10:05:00", "10:07:00"),
        ]
    },
}


def client_for(responses: dict[str, Any], missing_status: int = 404) -> GitHubClient:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path in responses:
            return httpx2.Response(200, json=responses[request.url.path])
        return httpx2.Response(missing_status)

    return GitHubClient(SecretStr("test-token"), transport=httpx2.MockTransport(handler))


def test_backfill_saves_every_attempt_and_can_be_repeated(engine: Engine):
    for _ in range(2):
        result = backfill(engine, client_for(RESPONSES), "example-org/shop", SINCE, UNTIL)
        assert result == BackfillResult(runs=1, attempts=2, jobs=4)

    with Session(engine) as session:
        attempts = session.scalars(select(RunAttempt).order_by(RunAttempt.attempt))
        assert [(a.attempt, a.conclusion) for a in attempts] == [(1, "failure"), (2, "success")]
        jobs = session.scalars(select(Job).order_by(Job.id))
        assert [(j.id, j.name, j.carried_over) for j in jobs] == [
            (1, "lint", False),
            (2, "tests", False),
            (3, "lint", True),
            (4, "tests", False),
        ]


def test_a_deleted_attempt_is_skipped(engine: Engine):
    responses = {k: v for k, v in RESPONSES.items() if not k.endswith("attempts/1")}

    result = backfill(engine, client_for(responses), "example-org/shop", SINCE, UNTIL)

    assert result == BackfillResult(runs=1, attempts=1, jobs=2, skipped=1)


def test_a_permission_error_stops_the_backfill(engine: Engine):
    responses = {k: v for k, v in RESPONSES.items() if not k.endswith("jobs")}

    with pytest.raises(GitHubError):
        backfill(engine, client_for(responses, 403), "example-org/shop", SINCE, UNTIL)
