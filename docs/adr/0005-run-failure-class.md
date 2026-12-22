# 0005. Failure class of a run whose jobs failed for different reasons

- **Status:** Accepted
- **Date:** 2026-12-22

## Context

ADR-0003 gives every failed *job* one class. A run can contain several failed jobs, for
example a compile error (`regression`) next to an OOM kill (`system`). Dashboards and
alerts need one class per run.

## Decision

The run gets the first class, in this order, that any of its failed jobs has:

`config` → `regression` → `system` → `flaky` → `unknown`

The order answers "what stops this run from going green?". A re-run fixes neither a
configuration error nor a regression, so they come first.

This differs from the job order in ADR-0003 on purpose. There, one failure has
conflicting evidence and we pick the best explanation. Here, several separate failures
are all real and we pick the most important one.

## Alternatives

- **Reuse the job order.** One rule to remember, but an OOM in one job would hide a real
  regression in another.
- **The class most jobs have.** One root cause can fail one job or twenty, so counting
  jobs measures how the workflow is split up, not what matters.
- **Several classes per run.** More complete, but a run would be counted more than once
  in the metrics.

## Consequences

- The run class is derived from the job classes. It is implemented with the classifier
  in Milestone 2.
- `unknown` comes last, so an unclassified job can hide behind a `flaky` one. Job-level
  data still shows it.
