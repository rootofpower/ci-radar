# 0010. httpx2 for the GitHub client

- **Status:** Accepted
- **Date:** 2026-12-22

## Context

ADR-0001 left the choice between `httpx` and its successor `httpx2` open. The tests
already need `httpx2`, because Starlette's `TestClient` uses it.

## Decision

Use `httpx2`, wrapped in a small client of our own (`ci_radar.github.client`) that
handles retries, rate limits and pagination.

## Alternatives

- **`httpx`.** More examples online, but we would ship and update two nearly identical
  libraries.
- **PyGithub or githubkit.** They cover the whole API. We need four endpoints, and rate
  limits and the 1,000-result limit are things this project should handle visibly.

## Consequences

- `httpx2` is younger, so fewer answers exist online. Its API is close to `httpx`, and all
  calls are in one file, which keeps a change of library cheap.
- Milestone 1 supports token authentication only. GitHub App authentication is added when
  live data is connected (Milestone 6).
