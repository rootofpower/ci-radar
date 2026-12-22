# Fixture sources

Every fixture in this directory is either **synthetic** (written for this project) or
comes from a **public open-source repository**, cited below. No employer code, logs,
hostnames or pipeline names are ever used. All logs are redacted (AGENTS.md §9)
before they are committed.

| Path | Kind | Source | Notes |
|---|---|---|---|
| `webhooks/*.json` | synthetic | written for this project | Follow the shape of GitHub's `workflow_run` and `workflow_job` payloads, reduced to relevant fields. They include a failed run, a re-run, a late event and a job whose run event is missing. |
