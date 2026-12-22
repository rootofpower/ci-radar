# 0012. Rule format, rule set version and corpus split

- **Status:** Accepted
- **Date:** 2026-12-22

## Context

AGENTS.md §3.1 asks for versioned rules and a corpus split into `train/` and `holdout/`.
ADR-0004 defines who labels the holdout. Some details were still open.

## Decision

1. **`regression` means that the author must change the code or the pull request.** This
   includes linters, formatting and release-note checks. `config` is for problems of the
   pipeline itself.
2. **Class first, priority second.** Rules are tried in the class order of ADR-0003.
   `priority` only decides between rules of the same class. Rules for `config` and `system`
   must therefore be precise, because they win over everything after them.
3. **The rule set version is a hash** of everything in the rules that affects results.
4. **Every log rule carries an example it must match.** A rule file with a mistake stops the
   service at startup.
5. **The corpus is split by repository.** Logs of one project resemble each other, so
   the same failure on both sides would make the score too good. The playground is used
   for training only, which is stricter than the 25% that ADR-0004 allows.
6. **Selection uses metadata only** (conclusion, workflow, step, re-run result), with at most
   one log per workflow and failed step, and not the text of the log.
7. **The labeler also sees whether a later attempt passed.** `flaky` cannot be recognised
   from one log, and the classifier has the same fact.
8. Only repositories with an MIT, Apache-2.0 or BSD licence are used.

## Alternatives

- **A version number edited by hand.** Easier to read, but someone will forget to change it.
- **A random split.** Simpler, but it leaks near-identical logs into the holdout.
- **Priority across all classes.** More flexible, but each new rule could silently change the
  precedence that ADR-0003 fixed.

## Consequences

- Hash versions have no order. `classified_at` shows which answer is newer.
- Logs that nobody can decide on are labeled `unsure` and left out. Their number must be
  reported next to the score.
- Repositories that answered too slowly were skipped, so very large projects are
  under-represented.
