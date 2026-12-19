# 0001. Technology stack

- **Status:** Accepted
- **Date:** 2026-12-19

## Context

ci-radar receives GitHub webhooks, calls the GitHub REST API, stores run and test
history, classifies failures and exposes Prometheus metrics. The expected load is
small: hundreds of webhook deliveries per hour for a handful of repositories. The
heavy work (downloading logs and artifacts, parsing) happens in a background worker,
not in the request path.

The project is maintained by one person who must be able to explain every part of
it. Simplicity and debuggability matter more than peak throughput.

## Decision

| Concern | Choice |
|---|---|
| Language | **Python 3.13 only.** ci-radar is an application, not a library, so there is no reason to support several interpreter versions. |
| Packaging | **uv** with `pyproject.toml` and a committed `uv.lock`. |
| Build backend and version | **hatchling + hatch-vcs.** The version comes from git tags (`v0.1.0` → `0.1.0`; untagged commits get `0.1.1.devN+g<sha>`). The Docker build context has no `.git`, so the image build receives the version as the `VERSION` build argument. |
| Web | **FastAPI + Uvicorn**, built through an app factory (`create_app()`). |
| Database | **PostgreSQL**, accessed through **SQLAlchemy 2.0 (typed ORM) + psycopg 3**, with **Alembic** migrations (from Milestone 1). |
| Sync or async | **Synchronous code everywhere.** FastAPI runs `def` endpoints in a thread pool; the worker is a plain loop. |
| Tests and the database | **No SQLite.** Pure logic (classifier, flip rate, DORA math, parsers) does not touch the database and is unit-tested without one. Code that does touch the database is tested against real PostgreSQL started by `testcontainers`, both locally and in CI. |
| HTTP client | `httpx` family. Whether to use `httpx` or its successor `httpx2` for the GitHub client is decided in Milestone 1. (Tests already use `httpx2`, which Starlette's `TestClient` now requires.) |
| Metrics | `prometheus_client` |
| CLI | `typer` |
| Quality | `ruff` (lint + format), `mypy --strict`, `pytest` + `pytest-cov`, `pre-commit` |
| Container | Multi-stage build: Debian trixie + uv build stage, **`gcr.io/distroless/python3-debian13:nonroot`** runtime. Numeric non-root UID `65532`, read-only root filesystem, base images pinned by digest. |
| Local stack | `docker compose` (grows milestone by milestone) |
| Kubernetes | Helm chart in `deploy/helm/ci-radar` (Milestone 7) |
| Release | GitHub Actions → GHCR, SBOM, cosign keyless signing (Milestone 7) |

## Alternatives

- **Go instead of Python.** A single static binary, a smaller image, and the language
  of the OpenTelemetry Collector and most Prometheus exporters. Rejected because the
  maintainer is far more fluent in Python, and the core of this project is text
  parsing and rule evaluation, where Python is productive and easy to read.
- **Async SQLAlchemy + asyncpg.** Higher concurrency per process. Rejected: at our
  load the gain is not measurable, and async code is harder to write, test and debug
  (event-loop blocking, async sessions, async fixtures).
- **SQLite for unit tests.** Fast and needs no Docker. Rejected because ci-radar relies on
  PostgreSQL-specific behaviour: `SELECT … FOR UPDATE SKIP LOCKED` for the job queue,
  `JSONB`, and `ON CONFLICT` upserts for idempotency. Tests that pass on SQLite would
  prove little about production. Keeping the logic database-free removes most of the
  need for a database in tests anyway.
- **Supporting Python 3.12 and 3.13.** Needs a CI matrix and limits the syntax we can
  use, with nobody benefiting.
- **`python:3.13-slim` runtime.** Easier to debug because it has a shell and `apt`.
  Rejected in favour of distroless: no shell and no package manager means a smaller
  attack surface and fewer CVEs to triage. Distroless also ships a `:debug` variant
  for emergencies.
- **Chainguard images.** Similar idea to distroless. Rejected because the free tier only
  offers the `latest` tag, which makes long-term pinning and reproducibility awkward.
- **Poetry or pip-tools.** Both work. uv is one fast tool for Python installs, virtual
  environments, locking and running tools.
- **A static version in `pyproject.toml`.** Simpler Docker builds. Rejected: a git tag
  is then the single source of truth for releases, and the version cannot drift from it.

## Consequences

- The runtime Python version is tied to Debian trixie's CPython 3.13. Moving to 3.14
  means moving to a newer distroless base, and the build stage must move with it.
- There is no shell in the image. Debugging uses the `:debug` image variant locally, or
  `kubectl debug` with an ephemeral container in Kubernetes.
- Every image build must pass `--build-arg VERSION=…`. `make image` and CI compute it
  with `hatchling version`. `pyproject.toml` lists `SETUPTOOLS_SCM_PRETEND_VERSION` in uv's
  `cache-keys` so that a changed version is never served from uv's build cache.
- Synchronous code uses one thread per in-flight request. This is fine for well under
  100 requests per second, which is far above what webhooks produce.
- Database tests need Docker on the developer machine and in CI.
