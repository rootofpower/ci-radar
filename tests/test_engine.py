from typing import Any

import pytest

from ci_radar.classify.engine import (
    TIMEOUT_ANNOTATION,
    Failure,
    Rerun,
    classify,
    is_failure,
    run_class,
)
from ci_radar.classify.excerpt import Line
from ci_radar.classify.rules import FailureClass, Rule, RuleSet, load_rules
from tests.conftest import ROOT


def rule(rule_id: str, failure_class: str, match: dict[str, Any], priority: int = 0) -> Rule:
    log = match.get("log")
    return Rule.model_validate(
        {
            "id": rule_id,
            "class": failure_class,
            "priority": priority,
            "component": "network" if failure_class == "system" else None,
            "match": match,
            "description": "test",
            "examples": [log] if log else [],
        }
    )


def failure(*texts: str, later: Rerun = "none", step: str = "Run tests") -> Failure:
    lines = [Line(number=n, text=text) for n, text in enumerate(texts, 1)]
    return Failure(conclusion="failure", failed_steps=[step], rerun=later, excerpt=lines)


RULES = RuleSet(
    version="test",
    rules=[
        rule("no-secret", "config", {"log": "missing secret"}),
        rule("reset", "system", {"log": "connection reset"}),
        rule("assertion", "regression", {"log": "AssertionError"}, priority=50),
        rule("lint-step", "regression", {"step": "(?i)lint"}),
    ],
)


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        (failure("AssertionError", "missing secret", "connection reset"), "no-secret"),
        (failure("AssertionError", "connection reset", later="passed"), "reset"),
        (failure("AssertionError", later="passed"), "rerun-passed"),
        (failure("AssertionError", later="failed"), "assertion"),
        (failure("AssertionError", step="Lint"), "assertion"),
        (failure("?", step="Lint"), "lint-step"),
        (failure("?", later="failed"), "rerun-failed-again"),
        (failure("?"), None),
    ],
)
def test_precedence(case: Failure, expected: str | None):
    result = classify(case, RULES)

    assert result.rule_id == expected
    assert (result.failure_class is FailureClass.UNKNOWN) == (expected is None)


def test_all_conditions_of_a_rule_must_hold():
    rules = RuleSet(
        version="test", rules=[rule("oom", "regression", {"step": "tests", "exit_code": 137})]
    )
    killed = "##[error]Process completed with exit code 137."

    assert classify(failure(killed), rules).evidence == [Line(number=1, text=killed)]
    assert classify(failure(killed, step="Build"), rules).rule_id is None
    assert classify(failure(killed.replace("137", "1")), rules).rule_id is None


def test_the_last_matching_lines_are_the_evidence():
    result = classify(failure(*["connection reset"] * 9), RULES)

    assert [line.number for line in result.evidence] == [5, 6, 7, 8, 9]


@pytest.mark.parametrize(
    ("conclusion", "line", "expected"),
    [
        ("failure", None, True),
        ("timed_out", None, True),
        ("success", None, False),
        ("cancelled", None, False),
        ("cancelled", Line(number=0, text=f"The job {TIMEOUT_ANNOTATION} of 1m"), True),
        ("cancelled", Line(number=7, text=f"echo {TIMEOUT_ANNOTATION}"), False),
    ],
)
def test_a_cancelled_job_is_a_failure_only_after_a_timeout(
    conclusion: str, line: Line | None, expected: bool
):
    assert is_failure(conclusion, [line] if line else []) is expected


def test_run_class_puts_first_what_a_rerun_cannot_fix():
    system, regression = FailureClass.SYSTEM, FailureClass.REGRESSION

    assert run_class([system, regression]) is regression
    assert run_class([FailureClass.UNKNOWN, FailureClass.FLAKY]) is FailureClass.FLAKY
    assert run_class([]) is None


def test_the_shipped_rules_load():
    assert load_rules(ROOT / "rules").rules
