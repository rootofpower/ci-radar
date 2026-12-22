# Security policy

## Reporting a vulnerability

Please report vulnerabilities **privately** through GitHub:
[Report a vulnerability](https://github.com/rootofpower/ci-radar/security/advisories/new).
Do not open a public issue for security problems.

You can expect an acknowledgement within a few days. This is a hobby project, so there
is no formal SLA.

## Supported versions

Only the latest release and the `main` branch receive fixes.

## What we do to stay secure

- Third-party GitHub Actions and pre-commit hooks are pinned to full commit SHAs and
  updated by Dependabot, which waits 7 days after each release before proposing it.
- Workflows deny all token permissions by default and grant them per job.
- `zizmor` and `actionlint` audit every workflow change in CI; `gitleaks` runs before
  every commit.
- The container image is distroless, runs as a numeric non-root user and works with a
  read-only root filesystem.
- Webhook signatures are verified with a constant-time comparison before anything else in
  the request is used.
- Emails and known secret formats are redacted from webhook payloads and API responses
  before they are stored. The same will apply to logs (Milestone 2).
