import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr

from ci_radar.github.client import GitHubClient, GitHubError

NOW = 1_000_000.0
REPO = {"id": 1, "full_name": "example-org/shop", "default_branch": "main", "private": False}
SINCE = datetime(2026, 12, 1, tzinfo=UTC)


def make_client(
    handler: Callable[[httpx2.Request], httpx2.Response],
) -> tuple[GitHubClient, list[float]]:
    sleeps: list[float] = []
    client = GitHubClient(
        SecretStr("test-token"),
        transport=httpx2.MockTransport(handler),
        sleep=sleeps.append,
        now=lambda: NOW,
    )
    return client, sleeps


def replies(*responses: httpx2.Response) -> Callable[[httpx2.Request], httpx2.Response]:
    queue = list(responses)
    return lambda request: queue.pop(0)


def run(run_id: int) -> dict[str, Any]:
    return {
        "id": run_id,
        "workflow_id": 1,
        "run_number": 1,
        "run_attempt": 1,
        "event": "push",
        "head_sha": "abc",
        "head_branch": "main",
        "status": "completed",
        "conclusion": "success",
        "created_at": "2026-12-01T00:00:00Z",
        "updated_at": "2026-12-01T00:00:00Z",
    }


@pytest.mark.parametrize(
    ("response", "expected_sleep"),
    [
        (httpx2.Response(429, headers={"retry-after": "7"}), 7),
        (
            httpx2.Response(
                403, headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(int(NOW) + 30)}
            ),
            31,
        ),
        (httpx2.Response(403, text="You have exceeded a secondary rate limit"), 60),
        (httpx2.Response(502), 1),
    ],
)
def test_temporary_errors_are_retried(response: httpx2.Response, expected_sleep: float):
    client, sleeps = make_client(
        replies(response, httpx2.Response(200, json=REPO, headers={"x-ratelimit-remaining": "41"}))
    )

    assert client.repository("example-org/shop").id == 1
    assert sleeps == [expected_sleep]
    assert client.rate_limit_remaining == 41


@pytest.mark.parametrize("status", [401, 403, 404])
def test_permanent_errors_are_not_retried(status: int):
    client, sleeps = make_client(replies(httpx2.Response(status, text="no")))

    with pytest.raises(GitHubError) as error:
        client.repository("example-org/shop")

    assert error.value.status == status
    assert sleeps == []


def test_network_errors_give_up_after_five_tries():
    def fail(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused")

    client, sleeps = make_client(fail)

    with pytest.raises(GitHubError, match="5 tries: ConnectError"):
        client.repository("example-org/shop")
    assert sleeps == [1, 2, 4, 8]


def test_pages_are_followed():
    link = '<https://api.github.com/page2>; rel="next"'
    client, _ = make_client(
        replies(
            httpx2.Response(
                200, json={"total_count": 2, "workflow_runs": [run(1)]}, headers={"link": link}
            ),
            httpx2.Response(200, json={"total_count": 2, "workflow_runs": [run(2)]}),
        )
    )

    runs = client.runs("example-org/shop", SINCE, SINCE + timedelta(days=1))

    assert [item.id for item in runs] == [1, 2]


def test_token_is_not_sent_to_another_host():
    link = '<https://evil.example/page2>; rel="next"'
    client, _ = make_client(
        replies(
            httpx2.Response(
                200, json={"total_count": 2, "workflow_runs": [run(1)]}, headers={"link": link}
            )
        )
    )

    with pytest.raises(GitHubError, match="another host"):
        list(client.runs("example-org/shop", SINCE, SINCE + timedelta(days=1)))


def test_windows_over_the_search_limit_are_split_without_gaps_or_overlap():
    windows: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        windows.append(request.url.params["created"])
        big = len(windows) == 1
        return httpx2.Response(
            200,
            json={
                "total_count": 1500 if big else 1,
                "workflow_runs": [run(0 if big else len(windows))],
            },
        )

    client, _ = make_client(handler)

    runs = client.runs("example-org/shop", SINCE, SINCE + timedelta(days=1))

    assert [item.id for item in runs] == [2, 3]
    assert windows[1:] == [
        "2026-12-01T00:00:00Z..2026-12-01T12:00:00Z",
        "2026-12-01T12:00:01Z..2026-12-02T00:00:00Z",
    ]


def test_responses_are_redacted():
    client, _ = make_client(
        replies(
            httpx2.Response(200, content=json.dumps({**REPO, "default_branch": "dev@example.com"}))
        )
    )

    assert client.repository("example-org/shop").default_branch == "[REDACTED]"
