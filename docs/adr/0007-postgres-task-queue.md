# 0007. Webhooks go through a PostgreSQL task queue

- **Status:** Accepted
- **Date:** 2026-12-22

## Context

GitHub drops a webhook delivery that is not answered within 10 seconds and does not
retry it. Processing can be slow or fail, and from Milestone 2 it includes log downloads.

## Decision

1. `POST /webhook` checks the signature, then stores the payload and a row in `tasks` in
   **one transaction**, and answers 202.
2. `X-GitHub-Delivery` is the primary key of the stored delivery, so a duplicate is ignored.
3. `ci-radar worker` takes tasks with `SELECT … FOR UPDATE SKIP LOCKED` and holds the
   row lock while it works. If the worker dies, PostgreSQL releases the lock and another
   worker can take the task.
4. A failed task is retried up to 5 times with growing delays, then marked `failed`.
   Invalid payloads are not retried, because they would fail the same way again.
5. The queue is generic (`kind` + `payload`), so later milestones add handlers, not queues.

## Alternatives

- **Process inside the request.** No worker needed, but a slow database or GitHub API
  would lose events.
- **Redis with Celery or RQ.** Mature, but it is one more service to run. Writing to
  PostgreSQL and Redis is also not atomic, so an event could be stored and never queued.
- **A lease (`locked_until`) instead of a held lock.** Better for tasks that run for
  minutes. It needs renewal and expiry logic that tasks of a few seconds do not justify.
- **`LISTEN/NOTIFY` instead of polling.** Lower latency, but polling would still be
  needed as a fallback. One indexed query per second is cheap.

## Consequences

- Delivery is *at least once*, so every handler must be idempotent.
- A running task keeps a transaction and a connection open. If tasks start taking
  minutes, switch to leases.
- A task that kills the whole worker process does not count as an attempt and would be
  taken again forever.
- Redelivering an event from GitHub's UI reuses the delivery ID and is ignored. The
  backfill is the way to repair data.
