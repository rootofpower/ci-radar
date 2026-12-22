# ci-radar

[![CI](https://github.com/rootofpower/ci-radar/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/rootofpower/ci-radar/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

**ci-radar tells you *why* your GitHub Actions pipelines go red, not just *that* they do.**
A failed job can mean the CI infrastructure broke (a runner died, an OOM kill, a
registry timeout), a test is flaky, the code has a real regression, or the pipeline
itself is misconfigured. Teams lose hours re-running jobs and reading logs to tell these
apart. ci-radar ingests GitHub Actions events and classifies every failure with a
transparent, versioned rule set. It detects flaky tests from re-runs and JUnit history,
computes the five DORA software-delivery metrics, and exports everything as Prometheus
metrics aligned with the OpenTelemetry CI/CD semantic conventions, with Grafana
dashboards and alerts.

> **Status: early development.** Milestones 0 (bootstrap) and 1 (ingestion) are done. See the [roadmap](#roadmap).
> The features described above are the goal; the roadmap shows what works today.

## How it works

```mermaid
flowchart LR
  GH["GitHub"] -- "webhooks: workflow_run, workflow_job, deployment_status" --> RX["Webhook receiver<br/>FastAPI"]
  RX --> Q[("PostgreSQL")]
  BF["Backfill CLI"] -- "REST API: runs, jobs, logs, artifacts" --> GH
  BF --> Q
  W["Worker"] -- "fetch failed-job logs + JUnit artifacts" --> GH
  Q <--> W
  W --> CL["Classifier<br/>rules/*.yaml"]
  W --> FL["Flakiness engine"]
  W --> DO["DORA engine"]
  Q --> API["REST API + /metrics"]
  API --> P["Prometheus"] --> G["Grafana dashboards"]
  P --> AM["Alertmanager"]
  API --> DG["Daily digest<br/>Slack/Telegram"]
```

## Why another tool?

| Existing tool | What it does | What ci-radar adds |
|---|---|---|
| [OpenTelemetry Collector `githubreceiver`](https://pkg.go.dev/github.com/open-telemetry/opentelemetry-collector-contrib/receiver/githubreceiver) | Turns `workflow_run` / `workflow_job` webhooks into **traces**; its scraper emits VCS metrics (`vcs.change.*`). | ci-radar does **not** re-implement tracing. It adds failure *classification*, test-level flakiness and DORA, and can run side by side with the receiver. |
| Prometheus exporters: [`cpanato/github_actions_exporter`](https://github.com/cpanato/github_actions_exporter), [`webdevops/github-workflow-exporter`](https://github.com/webdevops/github-workflow-exporter), [`gravitational/gha-exporter`](https://github.com/gravitational/gha-exporter), [`promhippie/github_exporter`](https://github.com/promhippie/github_exporter) | Run and job duration, status, consecutive failures | They do not answer *why* a run failed or *which tests* are flaky. |
| Flaky-test tools: [`flaky-tests-detection`](https://github.com/WithSecureOpenSource/flaky-tests-detection) (flip rate), [`flakemap`](https://github.com/anthonymerx/flakemap) | Test-history analysis from JUnit files | ci-radar combines test history **with** job-level infrastructure classification and re-run signals, in one service with metrics and alerts. |
| [Google Four Keys](https://github.com/dora-team/fourkeys) (archived), [Apache DevLake](https://github.com/apache/devlake), commercial DORA products | DORA dashboards | ci-radar is small and self-hostable, uses the current five-metric DORA model, and is explicit about what pipeline data can and cannot tell you. |

## Quickstart

Prerequisites: [uv](https://docs.astral.sh/uv/), Docker with Compose, GNU Make.

```bash
make install        # create the virtualenv, install git hooks
make check          # lint, type-check, test
make up             # build the image and start app, worker and PostgreSQL
make replay         # send signed example webhooks to the running stack
make down
```

Or run the published image directly:

```bash
docker run --rm ghcr.io/rootofpower/ci-radar:edge --version
```

### Load the history of a repository

With the local stack running, and a GitHub token in `CI_RADAR_GITHUB_TOKEN` (for a public
repository, a fine-grained token with public read-only access is enough):

```bash
docker compose -f deploy/compose/compose.yaml run --rm --no-deps -e CI_RADAR_GITHUB_TOKEN \
  app backfill --repo rootofpower/ci-radar-playground --days 30
```

The backfill can be repeated safely. It also repairs gaps left by lost webhooks.

### Receive live webhooks

Add a repository webhook that points to `https://<your-host>/webhook`, with content type
`application/json`, your secret, and the events *Workflow runs* and *Workflow jobs*. Put a
reverse proxy with TLS and a rate limit in front of ci-radar
([ADR-0009](docs/adr/0009-webhook-rate-limit.md)).

`make help` lists every target. `make demo` (the full stack on fixture data, no GitHub
token needed) is complete from Milestone 4.

## Roadmap

| Milestone | Scope | Status |
|---|---|---|
| M0 | Bootstrap: packaging, quality gates, container image, CI, ADRs | ✅ done |
| M1 | Ingestion: webhook receiver (HMAC, idempotency), data model, backfill CLI | ✅ done |
| M2 | Failure classification: rule engine, labeled corpus, precision/recall in CI | 🚧 in progress |
| M3 | Flaky tests: JUnit parsing (pytest, Surefire, Jest), re-run and flip-rate detection | |
| M4 | Prometheus metrics, Grafana dashboards, alert rules, `make demo` | |
| M5 | DORA metrics | |
| M6 | Live data from the [`ci-radar-playground`](https://github.com/rootofpower/ci-radar-playground) repository | |
| M7 | Helm chart, signed releases (cosign), daily digest | |

## Configuration

ci-radar is configured with environment variables. A command refuses to start if one it
needs is missing.

| Variable | Used by | Default | Meaning |
|---|---|---|---|
| `CI_RADAR_DATABASE_URL` | all commands | required | `postgresql://user:password@host:5432/name` |
| `CI_RADAR_WEBHOOK_SECRET` | `serve` | required | The webhook's secret, at least 16 characters |
| `CI_RADAR_GITHUB_TOKEN` | `backfill`, `worker` | required for `backfill` | Token with read access to Actions and Checks. Without it, the worker classifies failures without their logs |
| `CI_RADAR_GITHUB_API_URL` | `backfill`, `worker` | `https://api.github.com` | For GitHub Enterprise Server |
| `CI_RADAR_PAYLOAD_RETENTION_DAYS` | `worker` | `14` | How long redacted payloads and log excerpts are kept |
| `CI_RADAR_RULES_DIR` | `worker`, `classify` | `rules` (`/rules` in the image) | Directory with the classification rules |
| `CI_RADAR_WORKER_POLL_SECONDS` | `worker` | `1` | Pause between checks when the queue is empty |

Run `ci-radar migrate` before starting a new version. `/healthz` is the liveness probe and
`/readyz`, which checks the database, is the readiness probe.

## Limitations

- Early stage: ci-radar collects runs, jobs and steps today, but does not classify them yet.
- Failure classification is rule-based, so it is only as good as its rules. Precision and
  recall are measured on a held-out set of real logs ([ADR-0004](docs/adr/0004-holdout-corpus.md)).
- DORA "failed deployment" and "rework" signals are proxies (reverts, hotfix labels,
  incident issues). Pipeline data alone cannot fully determine user-facing failure.

## Documentation

- [Architecture decision records](docs/adr/README.md)
- [Learning notes](docs/learning/): what each milestone built and why, with interview-style questions
- [Security policy](SECURITY.md)
- [Design brief](AGENTS.md)

## How this project is built

ci-radar is a portfolio project built with an AI coding agent (Claude Code) from the
design brief in [AGENTS.md](AGENTS.md). The owner sets the requirements, makes the design
decisions (recorded as [ADRs](docs/adr/README.md)), reviews every pull request, and studies
each milestone through the [learning notes](docs/learning/).

## License

[Apache-2.0](LICENSE)
