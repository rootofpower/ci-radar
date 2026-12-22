# 0011. Classify and store an excerpt, not the whole log

- **Status:** Accepted
- **Date:** 2026-12-22

## Context

Logs of failed jobs in public repositories ranged from 16 KB to 2 MB in a sample of 24.
Most lines are unrelated to the failure, and some are misleading: a "connection reset" that
a retry fixed is not why the job failed. AGENTS.md §9 also limits how long logs are kept.

Two failures are not explained in the log at all. A job that hits `timeout-minutes` ends
as `cancelled`, like a job that a person stopped, and a runner that dies may upload no log.
GitHub reports both only as *annotations* on the job.

## Decision

1. The classifier sees an **excerpt**: the last 400 lines, plus every `##[error]` line (up
   to 200) with the 5 lines before it, plus the job's annotations.
2. The excerpt is built while the log is downloaded. The full log is never stored.
3. Colours, control characters, secrets and emails are removed first.
4. The excerpt is kept for `CI_RADAR_PAYLOAD_RETENTION_DAYS`. The class, the rule and up to
   5 evidence lines are kept without a time limit.
5. A cancelled job counts as a failure only if an annotation says that it timed out.
6. A missing log is retried during the first 3 minutes after the job. Later it is accepted
   as gone. An expired log never replaces an answer that was based on it.
7. The labeling tool and the evaluation use the same excerpt as the service.

## Alternatives

- **The whole log.** Never misses the cause, but finds more false causes and stores more
  private data.
- **Only the failed step.** The best cut in theory, but the downloaded job log does not mark
  reliably where a step begins.

## Consequences

- A cause that appears early, without an `##[error]` marker, is missed. The result is then
  `unknown`, which is honest, and not a wrong class.
- Every cancelled job costs one API request for its annotations.
- After the excerpt expires, new rules can only be applied if GitHub still has the log.
