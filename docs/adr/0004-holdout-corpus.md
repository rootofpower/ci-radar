# 0004. Holdout corpus: real logs, labeled blind

- **Status:** Accepted
- **Date:** 2026-12-19
- **Deviates from:** AGENTS.md §3.1, which allows a synthetic holdout set

## Context

Milestone 2 measures the classifier's precision and recall on a labeled *holdout* set
of CI logs. That number is meant to be quoted, for example "precision 87% on a held-out
set". Two things would make it meaningless:

1. **Self-grading.** If the same author writes the rules *and* invents the holdout logs,
   the logs naturally look like what the rules expect. The score is close to 100%, but it
   only shows that the author agrees with themselves. It is like a student writing their
   own exam.
2. **Tiny samples.** With about 40 logs in total, the holdout set has about 3 logs per
   class. 3 out of 3 correct is luck, not a precision of 100%.

## Decision

1. The **holdout set contains only real CI logs**: failed GitHub Actions jobs from public
   open-source repositories, plus logs from our `ci-radar-playground` repository. At most
   about 25% of the set comes from the playground, because we inject those failures ourselves.
2. The **project owner labels the holdout set blind**: they see a log excerpt and the five
   classes, with no rule hints and no suggested label. The AI agent that writes the rules
   does not label holdout data.
3. **Size target:** at least 60 logs and at least 8 per class where real examples can be
   found.
4. **Freeze before tuning.** The holdout manifest (file, label, source URL, SHA-256 of the
   file) is committed *before* rules are tuned. Rules are never tuned on holdout files.
   CI checks the manifest hashes.
5. **Report honestly.** The evaluation prints per-class precision and recall with the
   number of examples (support), a confusion matrix, and macro-F1. Any public claim states
   N, for example "precision 87% on 64 real held-out logs".
6. **Changing the holdout set resets the baseline.** That requires a note in
   `docs/metrics.md` explaining why.
7. The training set may mix synthetic and public logs. All logs are redacted (AGENTS.md
   §9) before they are committed, and every source is listed in `fixtures/SOURCES.md`.

## Alternatives

- **Synthetic holdout, as in the brief.** Cheap, but the resulting number cannot be defended.
- **The agent labels, the owner spot-checks.** Cheaper for the owner, but the labels
  still carry the rule author's bias.
- **Cross-validation over all logs.** Leaks information: the rules are hand-written while
  looking at the logs, so no fold is truly unseen.

## Consequences

- About 1–2 hours of owner time in Milestone 2 for labeling. A small labeling helper
  (excerpt and five choices) keeps it quick.
- Real `config` and `regression` failures may be rarer in public logs than `system`
  failures, so some classes may have fewer than 8 examples. The report shows this instead
  of hiding it.
- Precision on a small N has wide uncertainty. The report may add a 95% Wilson interval
  per class.
