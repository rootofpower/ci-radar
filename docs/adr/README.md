# Architecture Decision Records

Each non-trivial decision is recorded here using the template in [`template.md`](template.md):
**Context → Decision → Alternatives → Consequences**.
An accepted ADR is not edited to change its meaning; a new ADR supersedes it.

| ADR | Title | Status |
|---|---|---|
| [0001](0001-stack.md) | Technology stack | Accepted |
| [0002](0002-metric-label-cardinality.md) | Bounded metric label cardinality | Accepted |
| [0003](0003-failure-class-precedence.md) | Failure class precedence and classification history | Accepted |
| [0004](0004-holdout-corpus.md) | Holdout corpus: real logs, labeled blind | Accepted |
| [0005](0005-run-failure-class.md) | Failure class of a run whose jobs failed for different reasons | Accepted |
| [0006](0006-attempts-data-model.md) | Runs, attempts and carried-over jobs | Accepted |
| [0007](0007-postgres-task-queue.md) | Webhooks go through a PostgreSQL task queue | Accepted |
| [0008](0008-payload-redaction-retention.md) | Webhook payloads are redacted before storage and kept 14 days | Accepted |
| [0009](0009-webhook-rate-limit.md) | Webhook rate limiting belongs to the ingress | Accepted |
| [0010](0010-httpx2-github-client.md) | httpx2 for the GitHub client | Accepted |
| [0011](0011-log-excerpts.md) | Classify and store an excerpt, not the whole log | Accepted |
| [0012](0012-rule-format-and-corpus.md) | Rule format, rule set version and corpus split | Accepted |
