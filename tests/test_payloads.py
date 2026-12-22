"""Contract tests: the fixtures carry every field ci-radar relies on."""

from typing import Any

import pytest
from pydantic import BaseModel

from ci_radar.github.payloads import JobPayload, WorkflowJobEvent, WorkflowRunEvent

MODELS: dict[str, type[BaseModel]] = {
    "workflow_run": WorkflowRunEvent,
    "workflow_job": WorkflowJobEvent,
}


def test_webhook_fixtures_match_the_models(webhook_fixtures: list[dict[str, Any]]):
    for fixture in webhook_fixtures:
        MODELS[fixture["event"]].model_validate(fixture["payload"])


@pytest.mark.parametrize(
    ("attempt", "created", "completed", "expected"),
    [
        (2, "10:05:00", "10:01:00", True),  # finished before it was created: a copy
        (2, "10:05:00", "10:06:00", False),  # really ran again
        (2, "10:05:00", None, False),  # still running
        (1, "10:05:00", "10:01:00", False),  # a first attempt has nothing to copy
    ],
)
def test_carried_over(attempt: int, created: str, completed: str | None, expected: bool):
    job = JobPayload.model_validate(
        {
            "id": 1,
            "run_id": 1,
            "run_attempt": attempt,
            "head_sha": "abc",
            "name": "lint",
            "status": "completed" if completed else "in_progress",
            "conclusion": "success" if completed else None,
            "created_at": f"2026-12-01T{created}Z",
            "completed_at": f"2026-12-01T{completed}Z" if completed else None,
        }
    )

    assert job.carried_over is expected
