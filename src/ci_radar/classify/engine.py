"""The decision. Pure functions: no database, no network."""

import re
from collections.abc import Iterable
from typing import Literal

from pydantic import BaseModel

from ci_radar.classify.excerpt import Line
from ci_radar.classify.rules import FailureClass, Rule, RuleSet

MAX_EVIDENCE_LINES = 5
FAILED_CONCLUSIONS = frozenset({"failure", "timed_out", "startup_failure"})
# A job that hits `timeout-minutes` ends as `cancelled`. Only an annotation says why.
TIMEOUT_ANNOTATION = "has exceeded the maximum execution time"

_EXIT_CODE = re.compile(r"Process completed with exit code (\d+)")

# The same job in other attempts: a later one passed, or it failed in all of them.
Rerun = Literal["none", "passed", "failed"]


class Failure(BaseModel):
    """Everything the classifier knows about one failed job."""

    conclusion: str
    failed_steps: list[str]
    rerun: Rerun = "none"
    excerpt: list[Line]


class Classification(BaseModel):
    failure_class: FailureClass
    rule_id: str | None  # None only for `unknown`
    evidence: list[Line]


def is_failure(conclusion: str | None, excerpt: Iterable[Line]) -> bool:
    if conclusion == "cancelled":
        return any(line.number == 0 and TIMEOUT_ANNOTATION in line.text for line in excerpt)
    return conclusion in FAILED_CONCLUSIONS


def classify(failure: Failure, ruleset: RuleSet) -> Classification:
    """Apply the first matching rule. Rules are already sorted by class, then priority."""
    for failure_class in FailureClass:
        for rule in ruleset.rules:
            if rule.failure_class is failure_class:
                evidence = _match(rule, failure)
                if evidence is not None:
                    return Classification(
                        failure_class=failure_class, rule_id=rule.id, evidence=evidence
                    )
        # The two re-run signals of ADR-0003 are facts about attempts, not log patterns.
        if failure_class is FailureClass.FLAKY and failure.rerun == "passed":
            return Classification(failure_class=failure_class, rule_id="rerun-passed", evidence=[])
        if failure_class is FailureClass.REGRESSION and failure.rerun == "failed":
            return Classification(
                failure_class=failure_class, rule_id="rerun-failed-again", evidence=[]
            )
    return Classification(failure_class=FailureClass.UNKNOWN, rule_id=None, evidence=[])


def _match(rule: Rule, failure: Failure) -> list[Line] | None:
    """Return the matching lines, or None if a condition does not hold."""
    match = rule.match
    if match.conclusion is not None and match.conclusion != failure.conclusion:
        return None
    if match.step is not None and not any(match.step.search(s) for s in failure.failed_steps):
        return None
    evidence: list[Line] = []
    if match.exit_code is not None:
        lines = [
            line
            for line in failure.excerpt
            if (found := _EXIT_CODE.search(line.text)) and int(found[1]) == match.exit_code
        ]
        if not lines:
            return None
        evidence += lines
    if match.log is not None:
        lines = [line for line in failure.excerpt if match.log.search(line.text)]
        if not lines:
            return None
        evidence += lines
    # The last matches are the closest to the failure.
    return evidence[-MAX_EVIDENCE_LINES:]


# A re-run fixes neither a configuration error nor a regression (docs/adr/0005).
RUN_PRECEDENCE = (
    FailureClass.CONFIG,
    FailureClass.REGRESSION,
    FailureClass.SYSTEM,
    FailureClass.FLAKY,
    FailureClass.UNKNOWN,
)


def run_class(job_classes: Iterable[FailureClass]) -> FailureClass | None:
    """The class of a run, or None if none of its jobs failed."""
    return min(job_classes, key=RUN_PRECEDENCE.index, default=None)
