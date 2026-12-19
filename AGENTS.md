# ci-radar — CI Reliability Radar (agent brief)

> **How to use this file.** Put it in the root of a new, empty repository as `AGENTS.md` (or `AGENTS.md` for Claude Code) and tell the agent: *"Read AGENTS.md and start with Milestone 0."*
> "ci-radar" is a working title; rename freely.
> Research behind this brief was done in December 2026. Re-check versions before pinning them.

---

## 0. Working agreement for the agent (read first)

**Owner.** This is a learning and portfolio project: the owner must understand and be able to defend every design decision.

**Mode switch.** Set at the top of the session; the default is `explain`.
- `explain` — you implement. After each milestone you write `docs/learning/MNN.md`. It explains what was built and why, lists alternatives considered, and gives 5 interview questions the owner should be able to answer, with short answers.
- `owner-writes` — you write specs, interfaces, fixtures and failing tests. The owner writes the implementation. You review it afterwards.

**Rules.**
1. Work strictly milestone by milestone. At the end of each milestone, stop and report:
   - what was done;
   - how to verify it, as commands;
   - what is next.
   Wait for the owner's go-ahead before starting the next milestone.
2. Record every non-trivial decision as an ADR in `docs/adr/NNNN-title.md`, using the template Context → Decision → Alternatives → Consequences. ADR-0001 is the stack choice in §5.
3. **No employer code or data.** This tool is a clean-room, generic implementation. Never paste internal logs, hostnames or pipeline names from any company. All fixtures are synthetic or come from public open-source repositories, and their source is cited in `fixtures/SOURCES.md`.
4. Secrets: never log tokens, webhook secrets or raw log lines that could contain secrets. Redact before storing (see §9).
5. Pin every third-party GitHub Action to a **full commit SHA**, with the version in a comment. Mutable tags were hijacked in the March 2026 `aquasecurity/trivy-action` compromise. Enable Dependabot for `github-actions`.
6. Prefer small, reviewable commits with conventional-commit messages. Keep `main` green.
7. If a requirement here is ambiguous or seems wrong, ask before building on a guess.

---

## 1. Problem and pitch

CI pipelines go red for very different reasons:
- **CI system problems** — the runner died, a timeout, OOM, disk full, a registry or network error, rate limits;
- **flaky tests** — the test fails, then passes on re-run with the same commit;
- **real regressions** — compile errors or consistently failing tests.

Teams waste hours re-running jobs and reading logs to tell these apart. Dashboards that show only "success/failure per workflow" hide the difference.

**ci-radar** ingests GitHub Actions events and does four things:
1. **Classifies every failure** as `system` / `flaky` / `regression` / `config` / `unknown`, using a transparent, versioned rule set.
2. **Detects flaky tests** from re-runs and from test-result history (JUnit XML).
3. **Computes the five DORA software-delivery metrics** from deployments.
4. **Exports everything** as Prometheus metrics, with names aligned to the OpenTelemetry CI/CD semantic conventions. It ships Grafana dashboards, alert rules and a daily digest.

**CV bullet the finished project should justify.** Only claim it once it is true, with real numbers:
> Built **ci-radar**, an open-source CI reliability service (Python, FastAPI, PostgreSQL, Prometheus, Grafana, Helm). It classifies GitHub Actions failures into infra/flaky/regression with a versioned rule engine (precision X% on a held-out set), detects flaky tests from JUnit history, and exports DORA metrics and OTel-aligned CI/CD metrics. It is shipped as a cosign-signed image with a Helm chart.

---

## 2. Prior art and positioning (do not rebuild what exists)

| Existing thing | What it does | Our difference |
|---|---|---|
| OpenTelemetry Collector `githubreceiver` | Turns `workflow_run` / `workflow_job` webhooks into **traces**. Its scraper emits VCS metrics (`vcs.change.*`). | We do **not** re-implement tracing. We add failure *classification*, test-level flakiness and DORA. Optionally document running both side by side. |
| Prometheus exporters (`cpanato/github_actions_exporter`, `webdevops/github-workflow-exporter`, `gravitational/gha-exporter`, `promhippie/github_exporter`) | Run/job duration, status, consecutive failures | They do not answer *why* a run failed or *which tests* are flaky. |
| Flaky-test tools (`flaky-tests-detection` using flip rate, `flakemap`) | Test-history analysis from JUnit files | We combine test history **with** job-level infra classification and re-run signals in one service with metrics and alerts. |
| Google Four Keys (archived), DevLake, commercial DORA products | DORA dashboards | Ours is small, self-hostable, uses the current 5-metric DORA model, and is honest about its limitations. |

Write this table, with links, into the README "Why another tool?" section.

---

## 3. Domain definitions (source of truth)

### 3.1 Failure taxonomy

Every failed job, and the run it belongs to, gets exactly one `failure_class`:

| Class | Meaning | Typical evidence (examples, not exhaustive) |
|---|---|---|
| `system` | The CI infrastructure failed, not the code | runner lost communication or shutdown signal; job hit `timeout-minutes`; exit code 137 / OOM killer; "No space left on device"; DNS / connection reset / TLS errors while pulling deps or images; HTTP 429/5xx from registries or package mirrors; runner never assigned / queued too long |
| `flaky` | Non-deterministic failure | Same `head_sha` failed on attempt N and succeeded on attempt N+k without code change; a test whose history flip rate exceeds the threshold (§3.2) |
| `regression` | Deterministic code problem | compiler errors; tests failing consistently across re-runs |
| `config` | Pipeline definition or setup problem | invalid workflow syntax; missing secret or env var; action not found; permission denied on `GITHUB_TOKEN` |
| `unknown` | No rule matched | — |

`cancelled` and `skipped` conclusions are recorded but are **not** failures.

**Rule engine requirements:**
- Rules live in `rules/*.yaml`. Each rule has: `id`, `class`, `priority`, `match` (regex on log lines, step name, exit code or conclusion), `description`, `examples`.
- Rules are versioned. Every classification stores `rule_id` and `ruleset_version`, so results are explainable ("classified as system by rule `runner-lost-comm@v3`").
- Evaluation: keep a labeled corpus in `fixtures/logs/` with ≥40 synthetic or public logs, split into `train/` and `holdout/`. CI prints per-class precision and recall on `holdout/` and fails if the macro-F1 drops below the recorded baseline. Do **not** tune rules on `holdout/`.

### 3.2 Flakiness

- **Re-run signal (job level).** For one `(repo, workflow, head_sha)`, attempt 1 concluded `failure` and a later attempt concluded `success`. That is a `flaky` event on the jobs that flipped.
- **Re-run signal (test level).** A test case failed in one attempt and passed in a later attempt of the same SHA, according to JUnit artifacts.
- **History signal.** Flip rate over the last *N* runs of a test on the default branch: `flip_rate = (number of status changes) / (N − 1)`. The defaults *N* = 30 and threshold = 0.1 are configurable. This is the approach used by the `flaky-tests-detection` project; cite it.
- Support JUnit XML from pytest, Maven Surefire (JUnit 5) and Jest (`jest-junit`). Parse defensively: missing `time`, nested suites, `<rerunFailure>` / `<flakyFailure>` elements from Surefire.

### 3.3 DORA metrics (current model, five metrics)

Use DORA's own definitions (dora.dev, "DORA's software delivery performance metrics"):

| Metric | Group | Our computation |
|---|---|---|
| Change lead time | Throughput | Time from the commit's timestamp to the first successful production deployment that contains it. Use the compare API between the previously deployed SHA and the newly deployed SHA. |
| Deployment frequency | Throughput | Successful production deployments per period |
| Failed deployment recovery time | Throughput | Time from a failed deployment to the deployment that restores service (see failure detection below) |
| Change fail rate | Instability | Share of production deployments that were classified as failed |
| Deployment rework rate | Instability | Share of production deployments that were *unplanned* and caused by a production incident (hotfix/rollback) |

**Deployment source.** Configurable per repo:
- (a) GitHub Deployments: `deployment_status` events with state `success` to an environment in `production_environments` (default `["production","prod"]`); or
- (b) a named deploy workflow concluding `success` on the default branch.

**Failure / rework detection.** Configurable heuristics, documented with their limits:
- a deployment is "failed" if it is followed within `X` hours by a revert commit, a PR labeled `hotfix` or `rollback`, or an issue labeled `incident` referencing it;
- a deployment counts as "rework" if its PR carries the `hotfix` label or its commit message matches `^(revert|hotfix)`.

State clearly in the docs that **pipeline data alone cannot fully determine user-facing failure**. These are proxies.

### 3.4 Metric names

Follow the OpenTelemetry CI/CD semantic conventions, translated to Prometheus naming (dots become underscores, plus unit suffix and `_total` for counters):

| Exposed metric | Based on | Labels |
|---|---|---|
| `cicd_pipeline_run_duration_seconds` (histogram) | `cicd.pipeline.run.duration` | `repo`, `pipeline` (= workflow name), `result` (`success`, `failure`, `timeout`, `cancellation`, `skip`, `error`) |
| `cicd_pipeline_run_errors_total` (counter) | `cicd.pipeline.run.errors` | `repo`, `pipeline`, `error_type` (= our class: `regression`, `flaky`, `config`, `unknown`) |
| `cicd_system_errors_total` (counter) | `cicd.system.errors` | `repo`, `component` (`agent`, `scheduler`, `network`, `registry`), `error_type` (rule id family) |
| `cicd_worker_count` (gauge, optional) | `cicd.worker.count` | `state` (`available`, `busy`, `offline`) — only for self-hosted runners |
| `ciradar_flaky_tests` (gauge) | own | `repo` — number of tests above the flip-rate threshold |
| `ciradar_test_flip_rate` (gauge, **bounded top-N ≤ 20**) | own | `repo`, `test` |
| `ciradar_dora_*` (gauges per period) | own | `repo`, `environment` |
| `ciradar_github_rate_limit_remaining` (gauge) | own | `token_kind` |

**Cardinality rule.** Never put unbounded values (SHAs, run IDs, branch names, arbitrary test names) into labels. Test-level and run-level detail lives in PostgreSQL and is served via the API and reports. Document this rule in an ADR.

---

## 4. Architecture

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

- **Receiver.**
  - Validates `X-Hub-Signature-256` (HMAC-SHA256 with the webhook secret) using a constant-time compare.
  - Makes processing idempotent via `X-GitHub-Delivery`.
  - Stores the raw payload with a retention policy.
  - Returns 2xx fast; heavy work goes to the worker.
- **Worker.** A background job queue; keep it simple with a PostgreSQL-backed queue (`SELECT … FOR UPDATE SKIP LOCKED`), and record that in an ADR. Log download: the jobs-logs endpoint returns a redirect URL that **expires after about 1 minute**, so follow it immediately and stream the file.
- **GitHub auth.**
  - Preferred: a GitHub App. Installation tokens start at 5,000 requests/hour and scale with repos/users up to 12,500.
  - Local dev: a fine-grained PAT.
  - In-Actions mode: `GITHUB_TOKEN` (1,000 requests/hour per repo).
  - Always read `x-ratelimit-remaining` / `x-ratelimit-reset` and back off on 403/429. Respect `Retry-After`.
- **Least-privilege App permissions:**
  - `actions: read`, `checks: read`, `contents: read`, `deployments: read`, `metadata: read`, `pull_requests: read`, `issues: read`;
  - webhook events: `workflow_run`, `workflow_job`, `deployment_status`.
- Webhook payloads are capped at 25 MB by GitHub. Handle large payloads and missing deliveries; the backfill closes gaps.

---

## 5. Stack (ADR-0001)

| Concern | Choice | Why |
|---|---|---|
| Language | Python 3.12+ | The owner already knows Python, so it is defensible in interviews. Go is the alternative; record it in the ADR. |
| Packaging | `uv`, `pyproject.toml` | fast and reproducible |
| Web | FastAPI + Uvicorn | typed, async, easy to test |
| DB | PostgreSQL (SQLite allowed only for unit tests) + Alembic migrations | |
| HTTP client | `httpx` with retries | |
| Metrics | `prometheus_client` | |
| CLI | `typer` | `ci-radar backfill`, `ci-radar classify`, `ci-radar flaky`, `ci-radar dora` |
| Quality | `ruff`, `mypy --strict` on the core package, `pytest`, `pytest-cov`, `pre-commit` | |
| Container | multi-stage Dockerfile, non-root user, distroless or slim base | |
| Local stack | `docker compose`: app + worker + postgres + prometheus + grafana + alertmanager | |
| K8s | Helm chart in `deploy/helm/ci-radar` | |
| Release | GitHub Actions → GHCR image, SBOM, **cosign keyless signing**, GitHub Release with changelog | |

---

## 6. Repository layout

```
.
├── AGENTS.md                 # this brief
├── README.md
├── pyproject.toml
├── src/ci_radar/
│   ├── api/                  # FastAPI app, /webhook, /api, /metrics
│   ├── github/               # client, auth (App/PAT), rate limiting, pagination
│   ├── ingest/               # webhook handlers, backfill
│   ├── classify/             # rule loader, matcher, evaluation
│   ├── flaky/                # junit parsing, rerun + flip-rate detection
│   ├── dora/                 # deployments, lead time, CFR, recovery, rework
│   ├── digest/               # Slack/Telegram notifiers
│   ├── db/                   # models, migrations
│   └── worker.py
├── rules/                    # *.yaml classification rules (versioned)
├── fixtures/                 # webhook payloads, logs (train/holdout), junit xml, SOURCES.md
├── deploy/
│   ├── compose/              # docker-compose demo stack + provisioning
│   ├── helm/ci-radar/
│   └── grafana/dashboards/*.json
├── docs/
│   ├── adr/  ├── learning/  ├── architecture.md  ├── metrics.md  ├── dora.md  └── runbook.md
└── .github/workflows/        # ci.yml, release.yml, rules-eval.yml
```

---

## 7. Milestones and Definition of Done

Each milestone ends with: green CI, an updated README section, `docs/learning/MNN.md` (in `explain` mode), and a stop for the owner's review.

**M0 — Bootstrap**
- Repo skeleton, `pyproject`, pre-commit, ruff/mypy/pytest, Dockerfile, Makefile (`make test`, `make up`, `make demo`).
- CI workflow with SHA-pinned actions; Dependabot for pip and github-actions.
- ADR-0001 (stack) and ADR-0002 (cardinality rule).
- *DoD:* `make test` passes locally and in CI; `docker run ghcr.io/<owner>/ci-radar --version` works.

**M1 — Ingestion**
- Webhook endpoint with HMAC verification, idempotency and raw-payload storage.
- Models for repos, workflow runs, attempts, jobs, steps.
- Backfill CLI over the REST API with pagination and rate-limit handling.
- Recorded synthetic webhook fixtures and a replay script.
- *DoD:*
  - replaying fixtures produces the expected rows (asserted in tests);
  - an invalid signature returns 401;
  - a duplicate delivery is ignored;
  - backfill on a public repo works with a PAT.

**M2 — Failure classification**
- Log download for failed jobs; redaction (§9); rule engine; ≥15 rules across all classes.
- Labeled corpus with a train/holdout split; `rules-eval` CI job printing per-class precision/recall plus a confusion matrix.
- *DoD:* holdout macro-F1 is recorded as the baseline in `docs/metrics.md`; every classification is explainable via `rule_id`.

**M3 — Tests and flakiness**
- JUnit artifact download and parsing (pytest, Surefire, jest-junit).
- Re-run and flip-rate detection; `ci-radar flaky --repo X --window 30d --format md|json`.
- *DoD:* unit tests cover each parser with real-format fixtures; the report lists flaky tests with evidence (run links, attempts).

**M4 — Metrics, dashboards, alerts**
- `/metrics` exposition per §3.4.
- Grafana dashboards provisioned as code:
  - CI health overview;
  - failure-class breakdown over time;
  - top flaky tests;
  - queue/duration percentiles.
- Prometheus alert rules: system-error rate spike; flaky-test count above a threshold; GitHub rate limit below 10%.
- `make demo` runs the full stack on fixtures **without any GitHub token**.
- *DoD:* screenshots of each dashboard in `docs/img/`; a test fails if a forbidden high-cardinality label is ever emitted.

**M5 — DORA**
- Deployment ingestion (both sources from §3.3); the five metrics; a dashboard row; `docs/dora.md` with formulas, examples and limitations.
- *DoD:* the fixture scenario with known answers (e.g., 10 deploys, 2 failed, 1 hotfix) yields exactly the expected numbers in tests.

**M6 — Playground repo and live data**
- Create a public companion repo, `ci-radar-playground`, with:
  - deliberately flaky tests (seeded randomness);
  - a job that fails with exit 137;
  - a job that hits `timeout-minutes`;
  - a fake "deploy" workflow using GitHub Environments;
  - a scheduled workflow to generate history.
- Connect ci-radar to it via a GitHub App.
- *DoD:* two weeks of real data; dashboards show all failure classes; README links to the playground.

**M7 — Packaging and release**
- Helm chart with values, probes, resource requests and a ServiceMonitor option.
- Release workflow: build → SBOM → push to GHCR → cosign keyless sign → GitHub Release.
- Daily digest to a Slack webhook or Telegram bot.
- *DoD:* `helm install` on a kind cluster works from the docs; `cosign verify` with the documented identity/issuer succeeds.

**M8 — Stretch (pick at most two, ask the owner)**
- (a) **LLM-assisted triage** for `unknown` only:
  - opt-in; provider-agnostic interface;
  - logs redacted before sending; prompt and response stored for audit;
  - evaluated on the same holdout set;
  - the rule engine stays primary.
- (b) **OTLP export** of the same metrics via the OpenTelemetry SDK, plus an example Collector config running next to `githubreceiver` traces.
- (c) **Jenkins adapter** — ingest from the Jenkins JSON API — to show the design is CI-agnostic.
- (d) A GitHub Check / PR comment summarizing the classification for the PR's runs.

---

## 8. Testing strategy

- Unit tests for the parsers, rule matcher, flip-rate math and DORA math, with property-based tests (Hypothesis) for flip rate.
- Contract tests: webhook payload fixtures validated against the documented fields we rely on.
- Integration tests: docker compose + PostgreSQL in CI (service container).
- Golden-file tests for the Markdown reports.
- Coverage target ≥ 80% on `classify/`, `flaky/`, `dora/`.

## 9. Security and privacy

- Redact before storing or exporting:
  - anything matching common secret patterns (tokens, `ghp_`, `github_pat_`, AWS keys, JWTs, `password=`);
  - emails;
  - long base64 blobs.
- Keep raw logs for at most N days (configurable). Store only matched excerpts plus line numbers long-term.
- Webhook secret and App private key come from env or a mounted secret, never from the repo.
- The container runs as non-root with a read-only root filesystem.
- Rate-limit `/webhook`; reject bodies over 25 MB.

## 10. Documentation deliverables (portfolio quality)

- **README**:
  - one-paragraph pitch;
  - animated GIF or screenshots of the dashboards;
  - architecture diagram;
  - "Why another tool?" table;
  - quickstart (`make demo`);
  - configuration reference;
  - limitations.
- `docs/architecture.md`, `docs/metrics.md`, `docs/dora.md`, `docs/runbook.md` (what to do when an alert fires), `docs/adr/*`.
- `docs/learning/*` — interview preparation; keep it in the repo, it is useful to reviewers too.

## 11. Out of scope

- A UI beyond Grafana plus a minimal JSON API.
- Multi-tenant SaaS, user accounts, billing.
- Re-implementing CI tracing (use `githubreceiver`).

## 12. References

- DORA metrics (five metrics, current definitions): https://dora.dev/guides/dora-metrics/
- DORA metrics history (MTTR renamed to failed deployment recovery time; rework rate added): https://dora.dev/guides/dora-metrics/history/
- OpenTelemetry CI/CD metrics semantic conventions: https://opentelemetry.io/docs/specs/semconv/cicd/cicd-metrics/
- OpenTelemetry CI/CD attributes registry: https://opentelemetry.io/docs/specs/semconv/registry/attributes/cicd/
- OTel Collector GitHub receiver: https://pkg.go.dev/github.com/open-telemetry/opentelemetry-collector-contrib/receiver/githubreceiver
- CNCF blog, CI tracing with the GitHub receiver (2026): https://www.cncf.io/blog/2026/09/08/distributed-tracing-for-ci-pipelines-without-touching-a-single-workflow-file/
- GitHub REST rate limits: https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api
- GitHub webhook events and payloads: https://docs.github.com/en/webhooks/webhook-events-and-payloads
- Workflow jobs API (incl. log download URL expiry): https://docs.github.com/en/rest/actions/workflow-jobs
- Existing exporters: https://github.com/cpanato/github_actions_exporter, https://pkg.go.dev/github.com/webdevops/github-workflow-exporter, https://pkg.go.dev/github.com/gravitational/gha-exporter
- Flip-rate flaky detection: https://pypi.org/project/flaky-tests-detection
- Trivy GitHub Action supply-chain compromise and SHA pinning (GHSA-69fq-xp46-6x23): https://github.com/aquasecurity/trivy/security/advisories/GHSA-69fq-xp46-6x23
