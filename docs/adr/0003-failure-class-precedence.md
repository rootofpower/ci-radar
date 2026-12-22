# 0003. Failure class precedence and classification history

- **Status:** Accepted
- **Date:** 2026-12-19

## Context

Every failed job gets exactly one class: `system`, `flaky`, `regression`, `config`
or `unknown` (see AGENTS.md §3.1). The definitions overlap. Example:

> Attempt 1 dies with *"The runner has received a shutdown signal"*. Someone clicks
> **Re-run**, and attempt 2 is green.

The `system` row matches (the runner died). The `flaky` definition also matches (the
same `head_sha` failed and then passed). If this lands in `flaky`, the *flaky tests*
dashboard tells a team to fix tests that are not broken, and the real problem, unstable
infrastructure, stays hidden.

There is a second problem: timing. We classify attempt 1 as soon as it fails, when
attempt 2 does not exist yet. A later attempt can change the right answer.

## Decision

1. **Precedence.** When several classes have evidence, the job gets the first one in
   this order:

   `config` → `system` → `flaky` → `regression` → `unknown`

   | Class | Evidence |
   |---|---|
   | `config` | a log, step or conclusion rule (invalid workflow, missing secret, action not found, token permission denied) |
   | `system` | a log, step or conclusion rule (runner lost or shut down, timeout, exit 137 / OOM, disk full, network, registry 429/5xx) |
   | `flaky` | a later attempt of the same `(repo, workflow, head_sha)` succeeded, **and** no `config` or `system` evidence; or the test's flip rate is above the threshold |
   | `regression` | a log rule (compile error, assertion failure) or the job failed the same way in every attempt |
   | `unknown` | no evidence |

   Infrastructure evidence in the log wins over a successful re-run. `flaky` means
   non-deterministic code or tests, nothing else.

2. **`rerun_recovered` is stored separately**, as a boolean on the job. "A retry fixed
   it" stays visible and queryable even when the class is `system`.

3. **Classifications are append-only.** Each record stores the job, class, `rule_id`,
   `ruleset_version`, the evidence (matched line numbers and a redacted excerpt) and
   `classified_at`. The newest record is the current class. A job is reclassified when
   a new attempt arrives or when the rule set version changes. Old records are kept, so
   every answer can be explained, along with how it changed over time.

## Alternatives

- **"Flaky wins"**, the literal reading of the brief's re-run rule. Rejected for the
  dashboard-trust reason above.
- **Multi-label** (a job can be both `system` and `flaky`). More truthful, but metrics,
  alerts and dashboards need one answer per job. The evidence list keeps the
  secondary signals anyway.
- **Overwrite the class in place.** Simpler schema, but it loses explainability ("why
  did this say regression yesterday?") and makes rule-set changes impossible to audit.

## Consequences

- The database schema (Milestone 1) needs an attempts model and a classifications table
  with history.
- **Open question for Milestone 1:** how to derive the class of a *run* when its jobs
  failed for different reasons. *Answered in [ADR-0005](0005-run-failure-class.md).*
- **Open question for Milestone 4:** Prometheus counters cannot go down. If a run is
  counted as `regression` and later becomes `flaky`, a naive counter is wrong. Options
  include counting only settled classifications or exporting windowed gauges from the
  database. This is decided in the Milestone 4 design session.
