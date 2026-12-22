# 0009. Webhook rate limiting belongs to the ingress

- **Status:** Accepted
- **Date:** 2026-12-22

## Context

AGENTS.md §9 asks for a rate limit on `/webhook`. The endpoint is public, so anyone can
send requests to it.

## Decision

The reverse proxy or Kubernetes ingress in front of ci-radar limits the request rate.
The application does the checks that need its own knowledge: it stops reading a body at
25 MB and rejects a bad signature before it parses JSON or touches the database.

## Alternatives

- **An in-process counter.** Each replica would count separately, so the real limit would
  depend on the number of replicas. The request has also already reached Python.
- **A shared counter in PostgreSQL or Redis.** Correct across replicas, but it adds a
  database write per request, which is what an attacker wants.

## Consequences

- Running ci-radar on the internet without a proxy means running it without a rate limit.
  The README says so, and the Helm chart (Milestone 7) will include an example.
- The local compose stack has no rate limit. It listens on `127.0.0.1` only.
