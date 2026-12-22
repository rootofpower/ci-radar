"""Collect real failed-job logs from public repositories into `fixtures/logs/`.

Prints only counts, never log content: whoever writes the rules must not see the holdout.
Selection uses run metadata, not log text, so it does not favour what the rules expect.

Usage: CI_RADAR_GITHUB_TOKEN=... uv run scripts/collect_corpus.py {train,holdout}
"""

import argparse
import os
import random
import time
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from itertools import takewhile
from pathlib import Path
from typing import Any

from pydantic import SecretStr

from ci_radar.classify.corpus import Corpus
from ci_radar.classify.engine import FAILED_CONCLUSIONS, Failure, Rerun, is_failure
from ci_radar.classify.service import download_excerpt
from ci_radar.github.client import GitHubClient, GitHubError
from ci_radar.github.payloads import JobPayload

LOGS = Path(__file__).parent.parent / "fixtures" / "logs"
# No repository appears in both lists, so similar logs cannot end up on both sides.
REPOSITORIES = {
    "train": [
        "apache/airflow",
        "astral-sh/ruff",
        "home-assistant/core",
        "jestjs/jest",
        "kubernetes-sigs/kind",
        "prometheus/prometheus",
        "rootofpower/ci-radar-playground",
        "spring-projects/spring-boot",
    ],
    "holdout": [
        "apache/kafka",
        "argoproj/argo-cd",
        "babel/babel",
        "cilium/cilium",
        "django/django",
        "etcd-io/etcd",
        "helm/helm",
        "mui/material-ui",
        "open-telemetry/opentelemetry-collector-contrib",
        "pandas-dev/pandas",
        "pytest-dev/pytest",
        "quarkusio/quarkus",
        "scikit-learn/scikit-learn",
        "traefik/traefik",
        "vercel/next.js",
        "vitejs/vite",
        # Added in a second pass, before any labeling, to reach the target size.
        "apache/druid",
        "cli/cli",
        "eslint/eslint",
        "fastapi/fastapi",
        "fluxcd/flux2",
        "goreleaser/goreleaser",
        "grpc/grpc-go",
        "pnpm/pnpm",
        "psf/black",
        "strimzi/strimzi-kafka-operator",
        "tokio-rs/tokio",
    ],
}
LICENSES = {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause"}
RUNS_PER_QUERY = 50
SECONDS_PER_KIND = 20
PER_KIND = 3  # at most this many logs per repository and kind


@dataclass
class Found:
    sample_id: str
    source: str
    license_id: str
    failure: Failure


def collect(repo: str, token: SecretStr) -> list[Found]:
    with GitHubClient(token, sleep=lambda delay: time.sleep(min(delay, 2))) as client:
        license_id = _json(client, f"/repos/{repo}")["license"]["spdx_id"]
        if license_id not in LICENSES:
            return []
        found: list[Found] = []
        seen: set[tuple[str, str]] = set()  # (workflow, step): one log per kind of failure
        for kind in ("rerun", "failure", "cancelled"):
            count = 0
            deadline = time.monotonic() + SECONDS_PER_KIND
            for job, later in _candidates(client, repo, kind, deadline):
                steps = [s.name for s in job.steps if s.conclusion in {"failure", "cancelled"}]
                key = (job.workflow_name or "", steps[0] if steps else job.name)
                if key in seen:
                    continue
                excerpt = download_excerpt(
                    client, repo, job.id, with_log=job.conclusion != "cancelled"
                )
                if not excerpt or not is_failure(job.conclusion, excerpt):
                    continue
                seen.add(key)
                found.append(
                    Found(
                        sample_id=f"{repo.replace('/', '-').replace('.', '-')}-{job.id}",
                        source=f"https://github.com/{repo}/actions/runs/{job.run_id}/job/{job.id}",
                        license_id=license_id,
                        failure=Failure(
                            conclusion=job.conclusion or "",
                            failed_steps=steps,
                            rerun=later,
                            excerpt=excerpt,
                        ),
                    )
                )
                count += 1
                if count == PER_KIND:
                    break
        return found


def _candidates(
    client: GitHubClient, repo: str, kind: str, deadline: float
) -> Iterator[tuple[JobPayload, Rerun]]:
    """Yield at most one failed job per run, together with what happened to it later."""
    status = {"rerun": "success", "failure": "failure", "cancelled": "cancelled"}[kind]
    pages = 4 if kind == "rerun" else 1  # re-runs are rare, so look at more runs
    runs: list[dict[str, Any]] = []
    for page in range(1, pages + 1):
        query = f"status={status}&per_page={RUNS_PER_QUERY}&page={page}"
        runs += _json(client, f"/repos/{repo}/actions/runs?{query}")["workflow_runs"]
    if kind == "rerun":
        runs = [run for run in runs if run["run_attempt"] > 1]
    random.Random(repo).shuffle(runs)  # noqa: S311 - do not take only the newest
    wanted = {"cancelled"} if kind == "cancelled" else FAILED_CONCLUSIONS
    for run in runs:
        if time.monotonic() > deadline:
            return
        # Lazy: large workflows have hundreds of jobs, and the first failed one is enough.
        jobs = takewhile(lambda _: time.monotonic() < deadline, client.jobs(repo, run["id"], 1))
        job = next((job for job in jobs if job.conclusion in wanted), None)
        if job is None:
            continue
        outcome: Rerun = "none"
        for number in range(2, min(run["run_attempt"], 4) + 1):
            again = next(
                (
                    later.conclusion
                    for later in client.jobs(repo, run["id"], number)
                    if later.name == job.name and not later.carried_over
                ),
                None,
            )
            if again == "success":
                outcome = "passed"
                break
            if again in FAILED_CONCLUSIONS:
                outcome = "failed"
        yield job, outcome


def _json(client: GitHubClient, path: str) -> Any:
    return client._json(client._get(path))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=REPOSITORIES)
    split = parser.parse_args().split
    corpus = Corpus(LOGS / split)
    if corpus.labels():
        raise SystemExit(f"{split} is labeled, so it is frozen (docs/adr/0004)")
    done = {"/".join(sample.source.split("/")[3:5]) for sample in corpus.samples()}
    repositories = [repo for repo in REPOSITORIES[split] if repo not in done]
    token = SecretStr(os.environ["CI_RADAR_GITHUB_TOKEN"])

    def safely(repo: str) -> list[Found]:
        try:
            return collect(repo, token)
        except GitHubError as error:
            print(f"{repo}: {error}")
            return []

    with ThreadPoolExecutor(20) as pool:
        futures = {pool.submit(safely, repo): repo for repo in repositories}
        for future in as_completed(futures):
            found = future.result()
            for item in found:
                corpus.add(item.failure, item.sample_id, item.source, item.license_id)
            print(f"{futures[future]}: {len(found)}", flush=True)
    samples = corpus.samples()
    print(f"total {len(samples)}; later attempts: {Counter(s.rerun for s in samples)}")


if __name__ == "__main__":
    main()
