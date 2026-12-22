"""A small GitHub REST client: retries, rate limits and pagination."""

import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from types import TracebackType
from typing import Self

import httpx2
from pydantic import SecretStr, TypeAdapter

from ci_radar import __version__
from ci_radar.github.payloads import (
    AnnotationPayload,
    JobPage,
    JobPayload,
    RepositoryPayload,
    RunPage,
    RunPayload,
)
from ci_radar.redact import redact_json

logger = logging.getLogger(__name__)

_ANNOTATIONS = TypeAdapter(list[AnnotationPayload])
MAX_TRIES = 5
# GitHub returns at most this many runs for one `created` filter, however many exist.
SEARCH_LIMIT = 1000


class GitHubError(Exception):
    """GitHub refused a request, or kept failing after every retry."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class RateLimitedError(GitHubError):
    """The rate limit resets later than this client is willing to wait."""

    def __init__(self, retry_in: float) -> None:
        super().__init__(f"rate limited for {retry_in:.0f}s")
        self.retry_in = retry_in


class GitHubClient:
    """Synchronous client. `sleep` and `now` are injectable so tests do not wait."""

    def __init__(
        self,
        token: SecretStr,
        base_url: str = "https://api.github.com",
        *,
        max_sleep: float = 7200,
        transport: httpx2.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], float] = time.time,
    ) -> None:
        self._http = httpx2.Client(
            base_url=base_url,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token.get_secret_value()}",
                "User-Agent": f"ci-radar/{__version__}",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            timeout=30,
            transport=transport,
        )
        # Logs live on a storage host. A second client makes sure our token never goes there.
        self._storage = httpx2.Client(timeout=30, transport=transport)
        self._max_sleep = max_sleep
        self._sleep = sleep
        self._now = now
        self.rate_limit_remaining: int | None = None

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._http.close()
        self._storage.close()

    # --- Endpoints -----------------------------------------------------------

    def repository(self, full_name: str) -> RepositoryPayload:
        return RepositoryPayload.model_validate(self._json(self._get(f"/repos/{full_name}")))

    def runs(self, full_name: str, since: datetime, until: datetime) -> Iterator[RunPayload]:
        """Yield every run created in [since, until], in its latest attempt.

        A window with more than 1,000 runs is split in half until each part fits,
        because GitHub silently drops the rest.
        """
        window = f"{_timestamp(since)}..{_timestamp(until)}"
        response = self._get(
            f"/repos/{full_name}/actions/runs", {"created": window, "per_page": "100"}
        )
        page = RunPage.model_validate(self._json(response))
        if page.total_count > SEARCH_LIMIT:
            if until - since > timedelta(seconds=1):
                middle = (since + (until - since) / 2).replace(microsecond=0)
                yield from self.runs(full_name, since, middle)
                yield from self.runs(full_name, middle + timedelta(seconds=1), until)
                return
            logger.warning("more than %d runs in %s, some are lost", SEARCH_LIMIT, window)
        yield from page.workflow_runs
        for following in self._next_pages(response):
            yield from RunPage.model_validate(self._json(following)).workflow_runs

    def run_attempt(self, full_name: str, run_id: int, attempt: int) -> RunPayload:
        response = self._get(f"/repos/{full_name}/actions/runs/{run_id}/attempts/{attempt}")
        return RunPayload.model_validate(self._json(response))

    def jobs(self, full_name: str, run_id: int, attempt: int) -> Iterator[JobPayload]:
        response = self._get(
            f"/repos/{full_name}/actions/runs/{run_id}/attempts/{attempt}/jobs",
            {"per_page": "100"},
        )
        yield from JobPage.model_validate(self._json(response)).jobs
        for following in self._next_pages(response):
            yield from JobPage.model_validate(self._json(following)).jobs

    def annotations(self, full_name: str, job_id: int) -> list[str]:
        """Messages attached to a job. A job ID is also its check run ID."""
        response = self._get(
            f"/repos/{full_name}/check-runs/{job_id}/annotations", {"per_page": "100"}
        )
        page = _ANNOTATIONS.validate_python(self._json(response))
        return [f"{item.title}: {item.message}" if item.title else item.message for item in page]

    @contextmanager
    def job_log(self, full_name: str, job_id: int) -> Iterator[Iterator[str]]:
        """Stream the lines of a job log.

        GitHub answers with a link that expires after a minute, so it is followed at once.
        """
        response = self._get(f"/repos/{full_name}/actions/jobs/{job_id}/logs", redirect=True)
        try:
            with self._storage.stream("GET", response.headers["location"]) as log:
                if not log.is_success:
                    raise GitHubError(f"HTTP {log.status_code} for a log", log.status_code)
                yield log.iter_lines()
        except httpx2.TransportError as error:
            raise GitHubError(f"log download failed: {type(error).__name__}") from None

    # --- HTTP ----------------------------------------------------------------

    @staticmethod
    def _json(response: httpx2.Response) -> object:
        return redact_json(response.json())

    def _next_pages(self, response: httpx2.Response) -> Iterator[httpx2.Response]:
        while url := response.links.get("next", {}).get("url"):
            if httpx2.URL(url).host != self._http.base_url.host:
                raise GitHubError("pagination link points to another host")  # keep our token
            response = self._get(url)
            yield response

    def _get(
        self, url: str, params: dict[str, str] | None = None, *, redirect: bool = False
    ) -> httpx2.Response:
        problem = ""
        for attempt in range(MAX_TRIES):
            try:
                response = self._http.get(url, params=params)
            except httpx2.TransportError as error:
                problem = type(error).__name__
                delay = float(2**attempt)
            else:
                remaining = response.headers.get("x-ratelimit-remaining")
                if remaining is not None:
                    self.rate_limit_remaining = int(remaining)
                if response.is_success or (redirect and response.has_redirect_location):
                    return response
                problem = f"HTTP {response.status_code}"
                wait = self._retry_delay(response, attempt)
                if wait is None:
                    raise GitHubError(
                        f"{problem} for {response.request.url.path}", response.status_code
                    )
                if wait > self._max_sleep:
                    raise RateLimitedError(wait)
                delay = wait
            if attempt < MAX_TRIES - 1:
                logger.warning("GitHub request failed (%s), retrying in %.0fs", problem, delay)
                self._sleep(delay)
        raise GitHubError(f"gave up after {MAX_TRIES} tries: {problem}")

    def _retry_delay(self, response: httpx2.Response, attempt: int) -> float | None:
        """Seconds to wait before a retry, or None if retrying cannot help."""
        if response.status_code >= 500:
            return float(2**attempt)
        if response.status_code not in (403, 429):
            return None
        # The order follows GitHub's rate-limit documentation.
        if (retry_after := response.headers.get("retry-after", "")).isdigit():
            return float(retry_after)
        if response.headers.get("x-ratelimit-remaining") == "0":
            reset = float(response.headers.get("x-ratelimit-reset", "0"))
            return max(reset - self._now(), 0) + 1  # +1: clocks differ slightly
        if response.status_code == 429 or "rate limit" in response.text.lower():
            return float(60 * 2**attempt)
        return None  # a real "permission denied"


def _timestamp(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
