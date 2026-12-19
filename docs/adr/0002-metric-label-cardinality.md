# 0002. Bounded metric label cardinality

- **Status:** Accepted
- **Date:** 2026-12-19

## Context

Prometheus stores one time series for every unique combination of metric name and
label values. A label whose values are unbounded (a commit SHA, a run ID, a branch
name, a test name) creates a new series for every new value. Each active series costs
memory in the Prometheus head block, and queries over many series get slow. A busy
repository produces thousands of runs and tens of thousands of test cases per day, so
a single careless label can take Prometheus down. This is called a *cardinality explosion*.

The detail we care about (which run, which commit, which test) is still valuable. It
just does not belong in metric labels.

## Decision

1. Metric labels may only take values from **bounded sets**:

   | Label | Bounded by |
   |---|---|
   | `repo` | the configured list of repositories |
   | `pipeline` | workflow names of those repositories (tens per repo in practice) |
   | `result` | fixed enum: `success`, `failure`, `timeout`, `cancellation`, `skip`, `error` |
   | `error_type` | fixed enum of failure classes, or the rule family for system errors |
   | `component` | fixed enum: `agent`, `scheduler`, `network`, `registry` |
   | `environment` | the configured list of production environments |
   | `token_kind` | fixed enum: `app`, `pat`, `actions` |
   | `state` | fixed enum: `available`, `busy`, `offline` |
   | `test` | **only** in `ciradar_test_flip_rate`, and only for the current top N ≤ 20 tests per repo |

2. **Never** use these as labels: commit SHA, run ID, attempt number, job ID, branch,
   PR number, actor, raw test names outside the top N, log excerpts, URLs.
3. Run-level and test-level detail lives in PostgreSQL and is served by the JSON API and
   the reports. Dashboards link from a panel to the API instead of encoding detail
   in labels.
4. The top-N flip-rate gauge is produced by a custom collector at scrape time, so a
   test that drops out of the top N disappears from the output instead of
   leaving a stale series behind.
5. Milestone 4 adds a test that scrapes `/metrics` and fails if any label name is outside
   the allow-list, or if a label exceeds its bound.

## Alternatives

- **Labels for everything, rely on recording rules or relabeling to drop them.**
  Rejected: the damage (memory, ingestion) happens at scrape time, before rules run.
- **One metric per test.** Same explosion, just spread over metric names.
- **Exemplars.** An exemplar attaches a run ID or trace ID to a single sample without
  creating a new series. This is compatible with this ADR and may be added later to link
  a histogram bucket to a concrete run.
- **Send per-run detail to a log store (Loki) or traces (Tempo).** A valid design, but
  it is out of scope. Traces are already covered by the OpenTelemetry Collector's
  `githubreceiver`.

## Consequences

- From Prometheus alone you cannot drill down to a specific run. You follow a link to the
  API or report instead.
- `pipeline` is bounded only in practice. A repository that generates workflow names
  dynamically could still blow it up, so the number of pipelines per repo will be capped
  by configuration, with an "other" bucket.
- Reviewers must reject any new label that is not in the table above without a new ADR.
