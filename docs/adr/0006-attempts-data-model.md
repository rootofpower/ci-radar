# 0006. Runs, attempts and carried-over jobs

- **Status:** Accepted
- **Date:** 2026-12-22

## Context

Flaky detection compares attempts of the same run. "Re-run failed jobs" makes this
harder than it looks. The new attempt lists **all** jobs, including those that did not
run again. Those copies have new job IDs and the new attempt number. Counting them as
"ran again and passed" would invent successes.

Observed on 2026-12-19 in the playground (run 50532216672, job *JS tests*, attempt 2):
`created_at` 19:53:13, `started_at` 19:51:46, `completed_at` 19:51:57.

## Decision

1. The tables are `repositories` → `workflow_runs` → `run_attempts` → `jobs` → `steps`.
   GitHub's IDs are the primary keys. An attempt is keyed by `(run_id, attempt)`.
2. `jobs.carried_over` is true when `attempt > 1` and `completed_at < created_at`. A job
   cannot finish before it exists, so it must be a copy.
3. Jobs are matched across attempts by **name**, because the IDs change.
4. All writes are upserts, and a status never goes backwards
   (waiting → `in_progress` → `completed`). Webhooks may therefore arrive twice or in
   any order, and the backfill may run at any time.
5. A job event that arrives before its run event creates placeholder parent rows.

## Alternatives

- **Store only the latest attempt.** Simpler, but it deletes the evidence of flakiness.
- **Do not store carried-over jobs.** Then attempt 2 looks as if it had fewer jobs, and
  nobody can check the rule afterwards.
- **Compare start times with the previous attempt.** Works only if that attempt is
  already stored, which out-of-order webhooks do not guarantee.

## Consequences

- Queries about re-runs must filter on `NOT carried_over`.
- The rule relies on behaviour that GitHub does not document. If it changes, flaky
  results become wrong without an error, so the playground data should be re-checked.
- If a run event is lost, the attempt stays `queued` until a backfill repairs it.
