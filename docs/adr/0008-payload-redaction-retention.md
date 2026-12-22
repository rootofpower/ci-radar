# 0008. Webhook payloads are redacted before storage and kept 14 days

- **Status:** Accepted
- **Date:** 2026-12-22

## Context

Raw payloads are useful for debugging and for processing events again. They also contain
commit authors' emails, and commit messages may contain secrets. AGENTS.md §9 requires
redaction *before* storage.

## Decision

1. The signature is checked on the original bytes. Then every string in the JSON is
   redacted, and only the redacted version is stored.
2. API responses used by the backfill go through the same function.
3. The worker deletes payloads and finished tasks after `CI_RADAR_PAYLOAD_RETENTION_DAYS`
   (default 14).

## Alternatives

- **Store the original for a short time.** Best for debugging, but a database leak would
  expose emails and secrets.
- **Store no payload.** Best for privacy, but a bug in the processing code would lose
  events for good.
- **Store only the fields we use.** Less data, but new features could not use old payloads.

## Consequences

- The stored payload cannot be checked against its signature again.
- Redaction is pattern-based. It can miss an unknown secret format, or remove harmless
  text such as the `git@github.com` part of a clone URL.
- Runs, jobs and steps are kept without a time limit; only payloads expire.
